"""The upload round and the DEPENDS round, step by step (docs/upload_plan.md 4.6, 4.7); the CLI and the API call
this module only.

draft (add files, set `upload_as` and `dest_path`) -> plan (dry-run) -> commit (preflight, queued) -> run:
snapshot -> commit files -> g0 --no-env -> g1 -> g2 -> prune stale DEPENDS -> g5 -> finish. A failed step leaves the
job `failed` with `step` at that step and the knowledge base `stale`; `retry` runs again from there, `rollback`
puts docs/, the versions file, state.json and output/<run_id>/ back as they were and reloads Neo4j if needed.

DEPENDS round (LLM server on): snapshot of the G3 / G4 files -> g3 -> g4 -> g5 -> finish, on the whole corpus; the
LLM cache answers every unchanged pair. G4's exit code 4 (post-G4 checkpoint) stops the job in `needs_decision`
(decision 80): `decide load` runs G5 with those edges, `decide rollback` puts the files back.
"""

from __future__ import annotations

import functools
import json
import logging
import shutil
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from depgraph.core.config import Config
from depgraph.core.errors import CheckFailed, SetupError
from depgraph.core.layout import RunLayout
from depgraph.shared.common import wrong_stage_files
from depgraph.shared.envcheck import check_llm, check_neo4j
from depgraph.shared.files import changed_files, iter_jsonl, now_utc
from depgraph.shared.ingest.corpus import wrong_g1_files
from depgraph.shared.ingest.dataset import load_spec
from depgraph.shared.schemas import UploadAs, VersionRecord
from depgraph.shared.versions import load_version_records
from depgraph_upload import diff as graph_diff
from depgraph_upload.jobs import (
    FINISHED,
    ROLLBACK_STEP,
    TRANSITIONS,
    Confirmation,
    DeleteEntry,
    Job,
    JobFile,
    KBState,
    Progress,
    SensitiveOverride,
    StageRecord,
    acquire_lock,
    interrupted_jobs,
    job_seq,
    kb_guard,
    list_jobs,
    load_job,
    load_state,
    new_job_id,
    release_lock,
    require_idle,
    save_job,
    save_state,
    transition,
)
from depgraph_upload.match import Library, find_matches
from depgraph_upload.plan import PlanDelete, PlanFile, PlanResult, plan_upload
from depgraph_upload.purge import PurgeReport, check_purgeable, find, remove, scrub_judgements
from depgraph_upload.runner import (
    RunStage,
    brief,
    outcome,
    restore_files_snapshot,
    restore_output,
    snapshot_files,
    snapshot_output,
    subprocess_runner,
)
from depgraph_upload.store import (
    CommitItem,
    KBPaths,
    UploadRejected,
    backup_file,
    check_content,
    check_note,
    commit_files,
    docs_sha256,
    normalize_dest_path,
    normalize_filename,
    read_backup_manifest,
    restore_file,
    restore_files,
    stage_bytes,
)
from depgraph_upload.versions import (
    VersionChange,
    VersionDelete,
    add_versions,
    current_by_doc,
    delete_versions,
    init,
    write_records,
)

log = logging.getLogger("depgraph_upload")

UPLOAD_STEPS = ("commit", "g0", "g1", "g2", "prune", "g5", "finish")
DEPENDS_STEPS = ("g3", "g4", "g5", "finish")
PURGE_STEPS = ("purge", "g1", "g5", "finish")  # g1: the Version node shows the purge (decision 101)
STEPS = {"upload": UPLOAD_STEPS, "depends": DEPENDS_STEPS, "purge": PURGE_STEPS}
CHECKPOINT_THRESHOLD = 0.1  # G4's post-G4 checkpoint (g4_depends_cross.CHECKPOINT_MIN_EDGES_PER_SECTION)
STAGE_STATS = {"g1": "g1_structural", "g2": "g2_related", "g3": "g3_depends_within", "g4": "g4_depends_cross"}
STAGE_ARGS = {"g0": ["--no-env"]}  # preflight checks Neo4j itself; the LLM server may be off (decision 79)
MB = 1024 * 1024
VERSIONS_BACKUP, STATE_BACKUP = "versions.jsonl", "state.json"
SECTION_LISTS = ("sections_added", "sections_changed", "sections_removed")


F = TypeVar("F", bound=Callable[..., Any])


def _serial(method: F) -> F:
    """One job edit at a time in this process: each edit reads job.json and writes it back whole (API threads)."""

    @functools.wraps(method)
    def wrapper(self: UploadService, *args: Any, **kwargs: Any) -> Any:
        with self._edits:
            return method(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


def _version_note(job: Job, plan: PlanResult, f: JobFile) -> str | None:
    """Why a person let this file through (scan override, reviews), kept in the version record so it outlives the
    job folder."""
    notes = []
    if o := f.override:
        notes.append(f"sensitive-data override ({', '.join(o.kinds)}, {o.at}): {o.reason}")
    rules = [r.rule for r in plan.reviews if r.file_id in (None, f.file_id)]
    if rules and (c := job.confirmation):
        notes.append(f"confirmed ({', '.join(rules)}, {c.at}): {c.reason}")
    return "; ".join(notes) or None


def _with_purge(r: VersionRecord, purged: VersionRecord | None) -> VersionRecord:
    if purged is None:
        return r
    marks = ("purged_at", "purge_reason", "purged_by_job", "heading_path", *SECTION_LISTS)
    return r.model_copy(update={k: getattr(purged, k) for k in marks})


class StageFailed(Exception):
    """A step that failed; the job is already saved as failed."""

    def __init__(self, job: Job):
        super().__init__(job.error)
        self.job = job


class NeedsDecision(StageFailed):
    """G4 ended with exit code 4: the job waits in needs_decision for `decide load` or `decide rollback`."""


class UploadService:
    def __init__(
        self,
        cfg: Config,
        run_stage: RunStage | None = None,
        neo4j_check: Callable[[Config], dict[str, Any]] = check_neo4j,
        llm_check: Callable[[Config], dict[str, Any]] = check_llm,
    ):
        if not cfg.upload.enabled:
            raise SetupError(
                f"STOP: upload is off in {cfg.config_file.name}; it is on only for your own data "
                "(config/data.yaml, upload.enabled: true)"
            )
        if cfg.dataset.versions is None:
            raise SetupError(f"STOP: {cfg.config_file.name} has no dataset.versions; upload needs a versions file")
        try:
            spec, _ = load_spec(cfg.dataset.root)
        except (OSError, ValueError) as e:
            raise SetupError(f"STOP: dataset {cfg.dataset.root}: {e}") from None
        self.cfg = cfg
        self.kb = KBPaths(dataset_root=cfg.dataset.root, versions=cfg.dataset.versions, docs_dir=spec.docs_dir)
        self.id_prefix = spec.id_prefix  # not from the corpus manifest: G0 removes it while it rewrites the corpus
        self._run_stage = run_stage
        self._neo4j_check = neo4j_check
        self._llm_check = llm_check
        self._edits = threading.Lock()
        self.recovered = self.recover()

    # ---------------------------------------------------------------- reading

    def state(self) -> KBState:
        return load_state(self.kb)

    def depends_gap(self) -> str | None:
        """Why the graph's DEPENDS edges may be incomplete now; None when they are complete (decision 121)."""
        s = self.state()
        if s.kb_state == "updating":
            return "an update of the graph is running"
        if s.kb_state == "stale":
            return "the last job failed, so the graph may not match the documents"
        if s.pending_sections:
            return f"{len(s.pending_sections)} section(s) wait for the DEPENDS round"
        lay = self.cfg.layout
        if not (lay.edges_depends_within.exists() or lay.edges_depends_cross.exists()):
            return "DEPENDS has not been computed for this run"
        return None

    def job(self, job_id: str) -> Job:
        return load_job(self.kb, job_id)

    def jobs(self, limit: int | None = None) -> list[Job]:
        return list_jobs(self.kb, limit)

    def tree(self) -> list[dict[str, Any]]:
        """Every document in docs/: path, doc_id, title (from the run's corpus), sha256, current version order."""
        prefix = self.id_prefix
        titles: dict[str, str] = {}
        documents = self.cfg.corpus_dir / "documents.jsonl"
        if documents.exists():
            titles = {d["doc_id"]: d["title"] for d in iter_jsonl(documents)}
        current = current_by_doc(load_version_records(self.kb.versions))
        out = []
        for path, sha in sorted(docs_sha256(self.kb.docs).items()):
            doc_id = prefix + path
            version = current.get(doc_id)
            out.append(
                {
                    "path": path,
                    "doc_id": doc_id,
                    "title": titles.get(doc_id),
                    "sha256": sha,
                    "version": version.order if version else None,
                }
            )
        return out

    def versions_of(self, doc_path: str) -> list[VersionRecord]:
        """Every version of one document (oldest first); 404 when it has none."""
        doc_id = self.id_prefix + normalize_dest_path(doc_path)
        rows = sorted((r for r in load_version_records(self.kb.versions) if r.doc_id == doc_id), key=lambda r: r.order)
        if not rows:
            raise UploadRejected(f"no versions for {doc_path}", status=404)
        return rows

    # ---------------------------------------------------------------- checks before work is queued (API)

    def check_retry(self, job_id: str) -> Job:
        job = self.job(job_id)
        if job.status != "failed":
            raise UploadRejected(f"job {job_id} is {job.status}; only a failed job is retried", status=409)
        if job.step == ROLLBACK_STEP:
            raise UploadRejected(f"job {job_id} stopped while rolling back; roll it back again", status=409)
        return job

    def check_decide(self, job_id: str, choice: str) -> Job:
        job = self.job(job_id)
        if job.status != "needs_decision":
            raise UploadRejected(f"job {job_id} is {job.status}; nothing to decide", status=409)
        if choice not in ("load", "rollback"):
            raise UploadRejected(f"decision must be load or rollback, not {choice!r}")
        if choice == "rollback":
            self.check_rollback(job_id)
        return job

    def check_rollback(self, job_id: str) -> Job:
        job = self.job(job_id)
        if job.status not in ("succeeded", "failed", "needs_decision"):
            raise UploadRejected(f"job {job_id} is {job.status}; it cannot be rolled back", status=409)
        if job.kind == "purge":
            raise UploadRejected(f"job {job_id} is a purge; a purge cannot be undone", status=409)
        if job.purged_versions:  # its backup or snapshot held a purged version (decision 101)
            raise UploadRejected(f"job {job_id} cannot be rolled back: {self._purged_text(job)}", status=409)
        later = [
            j
            for j in self.jobs()
            if job_seq(j.job_id) > job_seq(job_id) and j.snapshot_taken and j.status not in ("rolled_back", "cancelled")
        ]
        if later:
            raise UploadRejected(f"job {later[-1].job_id} came after this one; roll that back first", status=409)
        missing = self._rollback_data_missing(job)
        if missing:
            raise UploadRejected(
                f"job {job_id} cannot be rolled back: its {missing} was removed (upload.keep_snapshots)", status=409
            )
        return job

    def _purged_text(self, job: Job) -> str:
        by_key = {f"{r.doc_id}@{r.order}": r for r in load_version_records(self.kb.versions)}
        return (
            "; ".join(
                f"version {r.order} of {r.doc_id} was purged on {r.purged_at} (reason: {r.purge_reason})"
                for r in (by_key[k] for k in job.purged_versions if k in by_key)
            )
            or f"it held a purged version ({', '.join(job.purged_versions)})"
        )

    def _rollback_data_missing(self, job: Job) -> str | None:
        """What a rollback of `job` needs that is no longer on disk (old snapshots are pruned by _cleanup)."""
        jp = self.kb.job(job.job_id)
        if job.committed and read_backup_manifest(jp.backup) is None:
            return "backup of docs/"
        if job.snapshot_taken:
            marker = jp.snapshot / ("taken.json" if job.kind == "upload" else "files.json")
            if not marker.exists():
                return "snapshot of the run folder"
        return None

    # ---------------------------------------------------------------- init

    def init(self) -> dict[str, Any]:
        """Version 1 of every document of the run's corpus (`depgraph-upload init`)."""
        require_idle(self.kb)
        n = init(self.kb, self.cfg.corpus_dir, now_utc())
        return {"versions_file": str(self.kb.versions), "documents": n}

    # ---------------------------------------------------------------- draft

    @_serial
    def create(self) -> Job:
        require_idle(self.kb)
        now = now_utc()
        job = Job(job_id=new_job_id(self.kb), kind="upload", created_at=now, updated_at=now, run_id=self.cfg.run_id)
        save_job(self.kb, job)
        return job

    def _editable(self, job_id: str) -> Job:
        job = self.job(job_id)
        if job.kind != "upload":
            raise UploadRejected(f"job {job_id} is a {job.kind} job", status=409)
        if job.status == "planned":
            transition(job, "draft")  # a change after the plan needs a new plan
            job.plan = None
        if job.status != "draft":
            raise UploadRejected(f"job {job_id} is {job.status}; files can change only before commit", status=409)
        return job

    @_serial
    def add_file(self, job_id: str, filename: str, data: bytes, file_id: str | None = None) -> JobFile:
        job = self._editable(job_id)
        lim = self.cfg.upload
        name = normalize_filename(filename)
        existing = {f.file_id for f in job.files}
        if file_id is None:
            file_id = f"f{len(job.files) + 1:03d}"
            while file_id in existing:
                file_id = f"{file_id}x"
        elif not file_id.isalnum() or len(file_id) > 40:
            raise UploadRejected(f"file id {file_id!r}: letters and digits only, at most 40", status=422)
        others = [f for f in job.files if f.file_id != file_id]
        if len(others) + 1 > lim.max_files:
            raise UploadRejected(f"a job holds at most {lim.max_files} files", status=413)
        check = check_content(data, int(lim.max_file_mb * MB))
        if sum(f.size for f in others) + check.size > lim.max_job_mb * MB:
            raise UploadRejected(f"a job holds at most {lim.max_job_mb:g} MB", status=413)
        stage_bytes(self.kb.job(job_id).incoming_file(file_id), data)
        old = next((f for f in job.files if f.file_id == file_id), None)
        new = JobFile.from_check(file_id, name, check)
        # shortcut: reads units.jsonl for every file, cache it on the service if jobs grow past ~50 files
        lib = Library.from_corpus(self.cfg.corpus_dir, self.id_prefix)
        new.matches = find_matches(name, data.decode("utf-8"), lib) if lib else []  # check_content: UTF-8
        if old is not None:  # replacing the bytes keeps the uploader's settings
            keep = ("upload_as", "dest_path", "note", "base_version")
            new = new.model_copy(update={k: getattr(old, k) for k in keep})
        job.files = [*others, new]
        save_job(self.kb, job)
        return new

    @_serial
    def update_file(
        self,
        job_id: str,
        file_id: str,
        upload_as: UploadAs | None = None,
        dest_path: str | None = None,
        note: str | None = None,
        base_version: int | None = None,
    ) -> JobFile:
        job = self._editable(job_id)
        f = job.file(file_id)
        if upload_as is not None:
            if upload_as == "initial":
                raise UploadRejected("upload_as must be new_knowledge or existing_knowledge_update")
            f.upload_as = upload_as
        if dest_path is not None:
            path = normalize_dest_path(dest_path)
            if path != f.dest_path:
                f.base_version = None  # it named a version of the other page
            f.dest_path = path
        if base_version is not None:
            f.base_version = base_version
        if note is not None:
            f.note = note
        save_job(self.kb, job)
        return f

    @_serial
    def override_file(self, job_id: str, file_id: str, reason: str) -> JobFile:
        """A person says the kinds the scan flagged in this file are false alarms (decision 97); plan again after."""
        job = self._editable(job_id)
        f = job.file(file_id)
        if not f.sensitive:
            raise UploadRejected(f"{f.filename}: the scan flagged nothing; there is nothing to override", status=409)
        if not reason.strip():
            raise UploadRejected("an override needs a reason", status=422)
        check_note("override reason", reason)
        f.override = SensitiveOverride(kinds=sorted(f.sensitive), reason=reason.strip(), at=now_utc())
        save_job(self.kb, job)
        return f

    @_serial
    def add_delete(self, job_id: str, dest_path: str, reason: str, replaced_by: str | None = None) -> Job:
        """Remove a document from docs/ when this job is committed (decision 117); checked fully at plan."""
        job = self._editable(job_id)
        path = normalize_dest_path(dest_path)
        if not reason.strip():
            raise UploadRejected(f"{path}: a delete needs a reason")
        check_note("delete reason", reason)
        if not (self.kb.docs / path).is_file():
            raise UploadRejected(f"{path} is not in docs/; nothing to delete", status=404)
        if any(d.dest_path == path for d in job.deletes):
            raise UploadRejected(f"{path} is already deleted in this job", status=409)
        replaced = normalize_dest_path(replaced_by) if replaced_by else None
        job.deletes.append(DeleteEntry(dest_path=path, reason=reason.strip(), replaced_by=replaced))
        save_job(self.kb, job)
        return job

    @_serial
    def remove_delete(self, job_id: str, dest_path: str) -> Job:
        job = self._editable(job_id)
        path = normalize_dest_path(dest_path)
        if not any(d.dest_path == path for d in job.deletes):
            raise UploadRejected(f"{path} is not deleted in this job", status=404)
        job.deletes = [d for d in job.deletes if d.dest_path != path]
        save_job(self.kb, job)
        return job

    @_serial
    def remove_file(self, job_id: str, file_id: str) -> Job:
        job = self._editable(job_id)
        job.file(file_id)
        job.files = [f for f in job.files if f.file_id != file_id]
        self.kb.job(job_id).incoming_file(file_id).unlink(missing_ok=True)
        save_job(self.kb, job)
        return job

    # ---------------------------------------------------------------- plan and commit

    @_serial
    def plan(self, job_id: str) -> Job:
        job = self._editable(job_id)
        if not load_version_records(self.kb.versions):
            raise UploadRejected("the knowledge base has no versions yet; run `depgraph-upload init` first", 409)
        missing = [f.filename for f in job.files if f.upload_as is None or f.dest_path is None]
        if missing:
            raise UploadRejected(f"set upload_as and dest_path for every file first: {', '.join(missing)}")
        jp = self.kb.job(job_id)
        files = [
            PlanFile(
                file_id=f.file_id,
                dest_path=f.dest_path,  # type: ignore[arg-type]  # checked above
                upload_as=f.upload_as,  # type: ignore[arg-type]
                sha256=f.sha256,
                incoming=jp.incoming_file(f.file_id),
                base_version=f.base_version,
                sensitive=f.sensitive,
                overridden=not f.blocked_kinds(),
            )
            for f in job.files
        ]
        deletes = [PlanDelete(**d.model_dump()) for d in job.deletes]
        result = plan_upload(self.kb, self.cfg.corpus_dir, jp.preview, files, self.cfg.scope.include, deletes)
        self._count_dropped_edges(result)
        current = current_by_doc(load_version_records(self.kb.versions))
        unversioned = [
            p.dest_path
            for p in result.committable()
            if p.detected_as == "existing_knowledge_update" and p.doc_id not in current
        ]
        if unversioned:  # commit_files would refuse them: they have no version to move to history
            raise UploadRejected(
                f"{', '.join(unversioned)} already in docs/ but have no version (outside the graph's scope when "
                "`depgraph-upload init` ran); upload to another path",
                status=409,
            )
        job.plan = result.model_dump(mode="json")
        transition(job, "planned")
        save_job(self.kb, job)
        return job

    def _count_dropped_edges(self, result: PlanResult) -> None:
        """DEPENDS and RELATED edges with an end in a deleted document, from the run's files (decision 117)."""
        if not result.deletes:
            return
        lay = self.cfg.layout
        owner = {s: d.dest_path for d in result.deletes for s in d.sections_removed}

        def count(paths: list[Path]) -> dict[str, int]:
            n: dict[str, int] = {}
            for p in (p for p in paths if p.exists()):
                for e in iter_jsonl(p):
                    for d in {owner.get(e["source"]), owner.get(e["target"])}:
                        if d is not None:
                            n[d] = n.get(d, 0) + 1
            return n

        depends, related = count([lay.edges_depends_within, lay.edges_depends_cross]), count([lay.edges_related])
        for d in result.deletes:
            d.depends_dropped, d.related_dropped = depends.get(d.dest_path, 0), related.get(d.dest_path, 0)

    @_serial  # a cancel or an edit during the Neo4j check waits, instead of being overwritten (decision 130)
    def commit(self, job_id: str, reason: str | None = None, reviews: Sequence[str] | None = None) -> Job:
        """Preflight, then queue the job (run() does the work). A plan with reviews needs a person's `reason`
        (decision 120); `reviews`: the keys that person was shown (None: the whole plan)."""
        job = self.job(job_id)
        if job.status != "planned" or job.plan is None:
            raise UploadRejected(f"job {job_id} is {job.status}; plan it first", status=409)
        require_idle(self.kb)
        plan = PlanResult.model_validate(job.plan)
        if not plan.committable() and not plan.deletes:
            raise UploadRejected("nothing to commit: every file is already in docs/ with the same bytes")
        # org rule: no secrets or personal data in the graph (it reaches the LLM, Neo4j and the viewer)
        flagged = {f.file_id: f for f in job.files if f.blocked_kinds()}
        blocked = [f"{p.dest_path} ({', '.join(flagged[p.file_id].blocked_kinds())})"
                   for p in plan.committable() if p.file_id in flagged]  # fmt: skip
        if blocked:  # the job ends here: its copies of the flagged text are removed (QA-020)
            transition(job, "cancelled")
            save_job(self.kb, job)
            self._drop_copies(job_id)
            raise UploadRejected(
                f"remove secrets or personal data first: {'; '.join(blocked)}. Job {job_id} is cancelled and its "
                "copies of the files are removed; add the files again in a new job. If it is a false alarm, a person "
                "can override the file with a reason before commit (`depgraph-upload override <job_id> <file_id> "
                '--reason "..."` or the Upload panel)',
                status=422,
            )
        if docs_sha256(self.kb.docs) != plan.docs_sha256:
            raise UploadRejected("docs/ changed since the plan; plan the job again", status=409)
        keys = [r.key for r in plan.reviews]
        if reviews is not None and set(reviews) != set(keys):  # another tab planned the job again
            raise UploadRejected("the plan changed since it was shown; read it again before you confirm", status=409)
        if keys and not (reason or "").strip():
            raise UploadRejected(
                f"{len(keys)} thing(s) to confirm with a reason before commit: "
                + "; ".join(r.text for r in plan.reviews),
                status=409,
            )
        if keys:
            check_note("confirm reason", reason or "")
        self._require_neo4j()
        if keys:
            job.confirmation = Confirmation(reviews=keys, reason=(reason or "").strip(), at=now_utc())
        transition(job, "queued")
        save_job(self.kb, job)
        return job

    # ---------------------------------------------------------------- purge (decision 101)

    def purge(self, doc_path: str, order: int, reason: str, execute: bool = False) -> PurgeReport | Job:
        """Dry run (default): what a purge of version `order` of `doc_path` would remove. `execute`: run it as a job."""
        if not reason.strip():
            raise UploadRejected("a purge needs a reason", status=422)
        check_note("purge reason", reason)
        doc_id = self.id_prefix + normalize_dest_path(doc_path)
        check_purgeable(load_version_records(self.kb.versions), doc_id, order)
        if not execute:
            return self._purge_find(doc_id, order, reason.strip(), self.kb.kb / "purge_dry_run")[0]
        require_idle(self.kb)
        self._require_neo4j()
        now = now_utc()
        purge = {"doc_id": doc_id, "order": order, "reason": reason.strip()}
        job = Job(job_id=new_job_id(self.kb), kind="purge", status="queued", created_at=now, updated_at=now,
                  run_id=self.cfg.run_id, purge=purge)  # fmt: skip
        save_job(self.kb, job)
        return self._execute(job)

    def _purge_find(self, doc_id: str, order: int, reason: str, work: Path) -> tuple[PurgeReport, Any, Any, Any]:
        records = load_version_records(self.kb.versions)
        v = next(r for r in records if r.doc_id == doc_id and r.order == order)
        oldest_first = list(reversed(self.jobs()))
        return find(self.kb, self.cfg, records, oldest_first, v, doc_id.removeprefix(self.id_prefix), reason, work)

    def _purge_step(self, job: Job) -> None:
        p = job.purge or {}
        doc_id, order, reason = p["doc_id"], p["order"], p["reason"]
        records = load_version_records(self.kb.versions)
        v = next(r for r in records if r.doc_id == doc_id and r.order == order)
        if not v.purged_by_job:  # a retry after this step finished finds it done
            report, paths, llm, emb = self._purge_find(doc_id, order, reason, self.kb.job(job.job_id).preview)
            key = f"{doc_id}@{order}"
            for jid in report.jobs:  # marked first: from here no rollback can restore what is being removed
                carrier = self.job(jid)
                if key not in carrier.purged_versions:
                    carrier.purged_versions.append(key)
                    save_job(self.kb, carrier)
            remove(self.cfg.paths.cache, paths, llm, emb)
            scrub_judgements(self.kb, self.cfg, doc_id, self.jobs(), write=True)
            purged = v.model_copy(update={"purged_at": now_utc(), "purge_reason": reason, "purged_by_job": job.job_id,
                                          "heading_path": [], "sections_added": [], "sections_changed": [],
                                          "sections_removed": []})  # fmt: skip
            write_records(self.kb.versions, [purged if r is v else r for r in records])
            job.diff = report.model_copy(update={"executed": True}).model_dump(mode="json")
        save_job(self.kb, job)

    def _require_neo4j(self) -> None:
        neo = self._neo4j_check(self.cfg)
        if neo.get("ok") is not True:
            raise UploadRejected(f"Neo4j is not reachable ({neo.get('error') or neo.get('status')})", status=503)

    @_serial
    def create_depends(self) -> Job:
        """A queued DEPENDS-round job; refused (no job made) when the LLM server or Neo4j cannot be reached."""
        require_idle(self.kb)
        if not self.cfg.layout.nodes.exists():
            raise UploadRejected("the run has no nodes.jsonl yet; upload or run g0-g2 first", status=409)
        llm = self._llm_check(self.cfg)
        if llm.get("ok") is not True:
            raise UploadRejected(f"the LLM server is not ready: {llm.get('error', 'see check-llm')}", status=503)
        self._require_neo4j()
        now = now_utc()
        job = Job(job_id=new_job_id(self.kb), kind="depends", created_at=now, updated_at=now, run_id=self.cfg.run_id)
        transition(job, "planned")
        transition(job, "queued")
        save_job(self.kb, job)
        return job

    def decide(self, job_id: str, choice: str) -> Job:
        """For a job in needs_decision: `load` the DEPENDS edges G4 wrote (run G5), or `rollback`."""
        job = self.check_decide(job_id, choice)
        if choice == "rollback":
            return self.rollback(job_id)
        job.decision = {**(job.decision or {}), "choice": "load", "decided_at": now_utc()}
        job.step = "g5"
        save_job(self.kb, job)
        return self._execute(job)

    def run(self, job_id: str) -> Job:
        """Run a queued (or failed: retry) upload job from its current step. Raises StageFailed on a failed step."""
        job = self.job(job_id)
        if job.status not in ("queued", "failed"):
            raise UploadRejected(f"job {job_id} is {job.status}; only a queued or failed job runs", status=409)
        if job.step == ROLLBACK_STEP:
            raise UploadRejected(f"job {job_id} stopped while rolling back; roll it back again", status=409)
        return self._execute(job)

    def _execute(self, job: Job) -> Job:
        """Run a job from `job.step` (or its first step) to the end, under the lock."""
        job_id = job.job_id
        try:
            state = load_state(self.kb)
            if state.kb_state in ("updating", "stale") and state.last_job != job_id:
                require_idle(self.kb)  # another job is running or waits to be retried / rolled back
            acquire_lock(self.kb, job_id)
        except UploadRejected as e:
            # it never started: say so in the job (the API worker only logs), leave the lock and state.json to
            # whoever holds them, and let it be retried (a queued job has no other way forward)
            job.error, job.retryable, job.progress = f"not started: {e}", True, None
            if job.status == "queued":
                transition(job, "failed")
            save_job(self.kb, job)
            raise StageFailed(job) from e
        steps = STEPS[job.kind]
        with kb_guard(self.kb):  # QA-009: `running` is on disk before the backup and snapshot, or the cancel won
            cancelled = load_job(self.kb, job_id).status == "cancelled"
            if not cancelled:
                transition(job, "running")
                job.error, job.retryable = None, False
                save_job(self.kb, job)
        if cancelled:
            release_lock(self.kb, job_id)  # (takes the guard itself)
            return load_job(self.kb, job_id)
        try:
            jp = self.kb.job(job_id)
            if not job.snapshot_taken and job.kind != "purge":  # a purge cannot be rolled back
                backup_file(jp.backup, STATE_BACKUP, self.kb.state)
                if job.kind == "upload":
                    backup_file(jp.backup, VERSIONS_BACKUP, self.kb.versions)
                    snapshot_output(self.cfg.out_dir, jp.snapshot)
                else:
                    snapshot_files(self._depends_outputs(), self.cfg.out_dir, jp.snapshot)
                job.snapshot_taken = True
            state = load_state(self.kb)
            state.kb_state, state.last_job = "updating", job_id
            save_state(self.kb, state)
            start = steps.index(job.step) if job.step in steps else 0
            for step in steps[start:]:
                job.step = step
                save_job(self.kb, job)
                self._step(job, step)
        except StageFailed:
            raise
        except Exception as e:
            # a refusal (docs/ changed since the plan, ...) comes back the same on every retry
            self._fail(job, f"{job.step}: {e}", retryable=not isinstance(e, UploadRejected))
            raise StageFailed(job) from e
        return job

    def retry(self, job_id: str) -> Job:
        self.check_retry(job_id)
        return self.run(job_id)

    # ---------------------------------------------------------------- steps

    def _runner(self, job: Job) -> RunStage:
        return self._run_stage or subprocess_runner(self.cfg.config_file, job.job_id)

    def _stage(self, job: Job, stage: str) -> None:
        jp = self.kb.job(job.job_id)

        def on_progress(tag: str, done: int, total: int) -> None:
            job.progress = Progress(stage=stage, done=done, total=total)
            save_job(self.kb, job)

        job.progress = Progress(stage=stage)
        save_job(self.kb, job)
        log = jp.logs / f"{stage}.log"
        if log.exists():  # a retry keeps the earlier attempt's log
            log.replace(log.with_name(f"{stage}.{len([s for s in job.stages if s.stage == stage])}.log"))
        before = self._stats_written(stage)
        res = self._runner(job)(stage, STAGE_ARGS.get(stage, []), log, on_progress)
        last_line = res.stderr_tail.strip().splitlines()[-1] if res.stderr_tail.strip() else ""
        rec = StageRecord(
            stage=stage,
            exit_code=res.exit_code,
            seconds=res.seconds,
            summary=brief(res.summary),
            error=None if res.exit_code == 0 else res.stderr_tail[-2000:],
        )
        job.stages.append(rec)
        job.progress = None
        asks = res.exit_code == 4 and job.kind == "depends" and stage == "g4"
        if res.exit_code == 0 or asks:
            self._check_files(stage, before)
        if asks:
            self._needs_decision(job)
        if res.exit_code != 0:
            kind = outcome(res.exit_code)
            self._fail(job, f"{stage} exited with code {res.exit_code}: {last_line}", retryable=kind == "retry")
            raise StageFailed(job)
        save_job(self.kb, job)

    def _stats_written(self, stage: str) -> tuple[int, int] | None:
        """Which stats file the stage has now: each run of G2, G3 and G4 replaces it."""
        path = self.cfg.layout.stats(STAGE_STATS.get(stage, stage))
        return (path.stat().st_mtime_ns, path.stat().st_ino) if path.exists() else None

    def _check_files(self, stage: str, before: tuple[int, int] | None) -> None:
        """A stage can say exit 0 and leave wrong files (QA CR-08, decisions 124 and 125). Found here, before G5,
        Neo4j still has the old graph. Raises CheckFailed."""
        if stage not in STAGE_STATS:
            return
        wrong = wrong_g1_files(self.cfg) if stage == "g1" else wrong_stage_files(self.cfg, STAGE_STATS[stage])
        if stage != "g1" and self._stats_written(stage) == before:  # G1 may skip: its files already match
            wrong.append("the stage wrote no new results")
        for earlier, name in STAGE_STATS.items():  # a retry reads damaged input and records it as its own
            if earlier == stage:
                break
            # a run made before the hashes were kept has none; only the outputs: a purge rewrites nodes.jsonl after G2
            wrong += changed_files(self.cfg.layout.root, self._stats(name).get("outputs_sha256", {}))
        if wrong:
            raise CheckFailed(f"STOP: files are not what the stages wrote: {', '.join(dict.fromkeys(wrong))}")

    def _needs_decision(self, job: Job) -> None:
        """G4's checkpoint failed: keep its files, stop before G5, and let a person decide (decision 80)."""
        g4 = self._stats("g4_depends_cross")
        checkpoint = g4.get("post_g4_checkpoint") or {}
        job.decision = {
            "reason": "post-G4 checkpoint: fewer cross-document DEPENDS per section than the threshold",
            "edges_per_section": checkpoint.get("value", g4.get("edges_per_section")),
            "threshold": CHECKPOINT_THRESHOLD,
            "edges": g4.get("edges"),
            "sections": g4.get("sections"),
            "llm": self._llm_summary(),
        }
        job.step = "g5"
        job.error = f"g4 checkpoint: {job.decision['edges_per_section']} edges per section < {CHECKPOINT_THRESHOLD}"
        job.progress = None
        transition(job, "needs_decision")
        save_job(self.kb, job)
        state = load_state(self.kb)
        state.kb_state, state.last_job = "stale", job.job_id
        save_state(self.kb, state)
        release_lock(self.kb, job.job_id)
        raise NeedsDecision(job)

    def _stats(self, name: str) -> dict[str, Any]:
        path = self.cfg.layout.stats(name)
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def _llm_summary(self) -> dict[str, Any]:
        """LLM calls of this round's G3 and G4 (calls, cache hits, new calls, seconds per call)."""
        g3, g4 = self._stats("g3_depends_within"), self._stats("g4_depends_cross")
        steps = {"g3": g3, "g4_def_use": g4.get("def_use") or {}, "g4_counterfactual": g4.get("counterfactual") or {}}
        keys = ("calls", "cache_hits", "new_calls", "seconds_per_call_mean")
        out: dict[str, Any] = {k: {x: v.get(x) for x in keys} for k, v in steps.items() if v}
        counted = ("calls", "cache_hits", "new_calls")
        out["total"] = {x: sum(int(v.get(x) or 0) for v in steps.values()) for x in counted}
        return out

    def _depends_outputs(self) -> list[Path]:
        """Every file G3 and G4 write in the run folder (a DEPENDS round snapshots and restores these)."""
        lay = self.cfg.layout
        return [
            lay.edges_depends_within,
            lay.depends_within_judgements,
            lay.depends_within_unsure,
            lay.def_use,
            lay.candidates,
            lay.edges_depends_cross,
            lay.depends_cross_judgements,
            lay.depends_cross_unsure,
            lay.stats("g3_depends_within"),
            lay.stats("g4_depends_cross"),
            lay.running("g3"),  # a rollback removes a marker the round left (decision 104)
            lay.running("g4"),
        ]

    def _step(self, job: Job, step: str) -> None:
        if step == "commit":
            self._commit_files(job)
        elif step == "purge":
            self._purge_step(job)
        elif step in ("g0", "g1", "g2", "g3", "g4"):
            self._stage(job, step)
        elif step == "prune":
            self._prune(job)
        elif step == "g5":
            job.reached_g5 = True  # G5 deletes this run's nodes first: from here a rollback must reload
            self._stage(job, "g5")
        elif step == "finish":
            self._finish(job)

    def _commit_files(self, job: Job) -> None:
        if job.committed:
            return
        plan = PlanResult.model_validate(job.plan)
        jp = self.kb.job(job.job_id)
        records = load_version_records(self.kb.versions)
        current = current_by_doc(records)
        files = {f.file_id: f for f in job.files}
        items = [
            CommitItem(
                dest_path=p.dest_path,
                source=jp.incoming_file(p.file_id),
                sha256=files[p.file_id].sha256,
                previous_order=current[p.doc_id].order if p.doc_id in current else None,
            )
            for p in plan.committable()
        ]
        if docs_sha256(self.kb.docs) != plan.docs_sha256:
            raise UploadRejected("docs/ changed since the plan; roll back this job and plan again", status=409)
        created = now_utc()
        try:
            gone = {d.dest_path: current[d.doc_id].order for d in plan.deletes}
            result = commit_files(self.kb, jp.backup, items, created, gone)
            changes = [
                VersionChange(
                    doc_id=p.doc_id,
                    title=[p.title] if p.title else [],
                    content_hash=files[p.file_id].sha256,
                    upload_as=p.upload_as,
                    detected_as=p.detected_as,
                    previous_history_path=result.history_paths.get(p.dest_path),
                    sections_added=p.sections.added,
                    sections_changed=p.sections.changed,
                    sections_removed=p.sections.removed,
                    note=_version_note(job, plan, files[p.file_id]),
                )
                for p in plan.committable()
            ]
            deleted = [
                VersionDelete(doc_id=d.doc_id, history_path=result.history_paths[d.dest_path], reason=d.reason,
                              replaced_by=d.replaced_by)
                for d in plan.deletes
            ]  # fmt: skip
            records = delete_versions(records, deleted, job.job_id, created)
            write_records(self.kb.versions, add_versions(records, changes, job.job_id, created))
        except BaseException:
            restore_files(self.kb, jp.backup)
            restore_file(jp.backup, VERSIONS_BACKUP, self.kb.versions)
            raise
        job.commit = result.model_dump(mode="json")
        job.committed = True
        save_job(self.kb, job)

    def _prune(self, job: Job) -> None:
        lay = self.cfg.layout
        before = RunLayout(self.kb.job(job.job_id).snapshot / "run")
        d = graph_diff.node_diff(before.nodes, lay.nodes)
        dropped = graph_diff.prune_depends(lay, d.touched_sections)
        state = load_state(self.kb)
        pending = (set(state.pending_sections) | set(d.sections_added) | set(d.sections_changed)) - set(
            d.sections_removed
        )
        state.pending_sections = sorted(pending)
        save_state(self.kb, state)
        job.diff = {"changes": d.model_dump(), "depends_dropped": dropped}
        save_job(self.kb, job)

    def _finish(self, job: Job) -> None:
        lay = self.cfg.layout
        state = load_state(self.kb)
        if job.kind == "upload":
            before = RunLayout(self.kb.job(job.job_id).snapshot / "run")
            d = graph_diff.node_diff(before.nodes, lay.nodes)
            job.diff = graph_diff.summary(before, lay, d, (job.diff or {}).get("depends_dropped", {}))
        elif job.kind == "depends":
            snap = self.kb.job(job.job_id).snapshot / "files"
            files = graph_diff.depends_files(lay)
            job.diff = {
                "depends_before": graph_diff.edge_counts(lay, [snap / lay.rel(f) for f in files]),
                "depends_after": graph_diff.edge_counts(lay, files),
                "pending_sections_judged": len(state.pending_sections),
                "llm": self._llm_summary(),
            }
            state.pending_sections = []  # cleared only when the round succeeded (plan 4.7)
        state.kb_state = "depends_pending" if state.pending_sections else "in_sync"
        state.last_job = job.job_id
        save_state(self.kb, state)
        transition(job, "succeeded")
        job.step = None
        save_job(self.kb, job)
        release_lock(self.kb, job.job_id)
        try:
            self._cleanup(job)
        except Exception:  # housekeeping: the job and the graph are already done, so it must not fail the job
            log.exception("cleanup after job %s failed", job.job_id)

    def _fail(self, job: Job, error: str, retryable: bool) -> None:
        job.error, job.retryable = error, retryable
        job.progress = None
        if "failed" in TRANSITIONS[job.status]:  # running, or a rollback of a succeeded / needs_decision job
            transition(job, "failed")
        save_job(self.kb, job)
        state = load_state(self.kb)
        state.kb_state, state.last_job = "stale", job.job_id
        save_state(self.kb, state)
        release_lock(self.kb, job.job_id)

    def _drop_copies(self, job_id: str) -> None:
        """The uploaded bytes and the preview of a job that will never commit (cancelled, or refused)."""
        jp = self.kb.job(job_id)
        shutil.rmtree(jp.incoming, ignore_errors=True)
        shutil.rmtree(jp.preview, ignore_errors=True)

    def _cleanup(self, job: Job) -> None:
        """Remove the preview; the previews of jobs planned before this one and never committed (their plan is out
        of date now: back to draft, QA-011); and snapshot/ + backup/ of finished or failed jobs beyond
        `upload.keep_snapshots`."""
        shutil.rmtree(self.kb.job(job.job_id).preview, ignore_errors=True)
        jobs = self.jobs()  # newest first
        older = jobs[[j.job_id for j in jobs].index(job.job_id) + 1 :]
        for old in older if job.kind == "upload" else []:  # a DEPENDS round leaves docs/, so plans stay valid
            if old.status != "planned":
                continue
            with self._edits:  # read again under the API's edit lock, or an edit made since `jobs()` is lost
                old = self.job(old.job_id)
                if old.status != "planned":
                    continue
                transition(old, "draft")
                old.plan = None
                save_job(self.kb, old)
            shutil.rmtree(self.kb.job(old.job_id).preview, ignore_errors=True)
        done = [j for j in jobs if (j.status in FINISHED or j.status == "failed") and j.snapshot_taken]
        for old in done[self.cfg.upload.keep_snapshots :]:
            jp = self.kb.job(old.job_id)
            shutil.rmtree(jp.snapshot, ignore_errors=True)
            shutil.rmtree(jp.backup, ignore_errors=True)

    # ---------------------------------------------------------------- cancel, rollback, recovery

    @_serial
    def cancel(self, job_id: str) -> Job:
        self.job(job_id)  # 404 for an unknown id, before the guard
        with kb_guard(self.kb):  # QA-009: the worker sets `running` under the same guard, so one of the two wins
            job = self.job(job_id)
            if job.status not in ("draft", "planned", "queued"):
                raise UploadRejected(f"job {job_id} is {job.status}; it cannot be cancelled (roll it back)", status=409)
            transition(job, "cancelled")
            save_job(self.kb, job)
        self._drop_copies(job_id)
        return job

    def rollback(self, job_id: str) -> Job:
        """Undo a job: docs/, versions file, state.json and the run folder as before it; Neo4j reloaded if G5 ran."""
        job = self.check_rollback(job_id)
        try:
            acquire_lock(self.kb, job_id)
        except UploadRejected as e:
            # QA-002: the API worker only logs; the job is what the panel reads (as _execute does for a retry)
            job.error = f"rollback not started ({now_utc()}): {e}"  # the time: a second refusal reads differently
            save_job(self.kb, job)
            raise
        jp = self.kb.job(job_id)
        job.step = ROLLBACK_STEP  # QA-001: written before any file is touched, so recover() can flag a crash
        save_job(self.kb, job)
        try:
            purged_since = False
            if job.committed:
                purged_since = self._keep_purge_marks(job)
                restore_files(self.kb, jp.backup)
                restore_file(jp.backup, VERSIONS_BACKUP, self.kb.versions)
            if job.snapshot_taken and job.kind == "upload":
                restore_output(jp.snapshot, self.cfg.out_dir)
            elif job.snapshot_taken:
                restore_files_snapshot(jp.snapshot, self.cfg.out_dir)
            restore_file(jp.backup, STATE_BACKUP, self.kb.state)
            if purged_since:  # the restored run folder still has the Version nodes from before the purge
                self._stage_for_rollback(job, "g1")
            if job.reached_g5:  # the job stays as it is until G5 has loaded the old graph again
                self._stage_for_rollback(job, "g5")
        except StageFailed:
            raise
        except Exception as e:
            job.step = ROLLBACK_STEP
            self._fail(job, f"rollback: {e}; roll back again", retryable=False)
            raise StageFailed(job) from e
        job.committed = False
        transition(job, "rolled_back")
        job.step, job.error = None, None
        save_job(self.kb, job)
        state = load_state(self.kb)
        state.last_job = job_id
        save_state(self.kb, state)
        release_lock(self.kb, job_id)
        shutil.rmtree(jp.preview, ignore_errors=True)
        return job

    def _keep_purge_marks(self, job: Job) -> bool:
        """Put the marks of purges made after `job` into its backup of the versions file, before that is restored
        (so a crash in between loses nothing). Returns whether there are any (decision 129)."""
        purged = {
            (r.doc_id, r.order): r
            for r in load_version_records(self.kb.versions)
            if r.purged_by_job and job_seq(r.purged_by_job) > job_seq(job.job_id)
        }
        if purged:
            saved = self.kb.job(job.job_id).backup / "kb" / VERSIONS_BACKUP
            old = load_version_records(saved)
            # only the marks: `is_current` and the other fields are those of the time before the job
            write_records(saved, [_with_purge(r, purged.get((r.doc_id, r.order))) for r in old])
        return bool(purged)

    def _stage_for_rollback(self, job: Job, stage: str) -> None:
        jp = self.kb.job(job.job_id)
        res = self._runner(job)(stage, [], jp.logs / f"{stage}_rollback.log", lambda *_: None)
        job.stages.append(StageRecord(stage=f"{stage}_rollback", exit_code=res.exit_code, seconds=res.seconds,
                                      summary=brief(res.summary)))  # fmt: skip
        if res.exit_code != 0:
            job.step = ROLLBACK_STEP
            self._fail(job, f"rollback: {stage} exited with code {res.exit_code}; roll back again", retryable=False)
            raise StageFailed(job)

    def recover(self) -> list[str]:
        """Jobs left `running` by a process that ended: undo a half-done commit, mark them failed (retry or roll
        back), knowledge base stale. Returns their ids."""
        out = []
        for job in interrupted_jobs(self.kb):
            jp = self.kb.job(job.job_id)
            if job.step == ROLLBACK_STEP:  # some files may be restored, others not: only a new rollback finishes it
                self._fail(job, "interrupted during rollback: the process ended; roll back again", retryable=False)
                out.append(job.job_id)
                continue
            if job.step == "commit" and not job.committed:
                restore_files(self.kb, jp.backup)
                restore_file(jp.backup, VERSIONS_BACKUP, self.kb.versions)
            self._fail(job, f"interrupted during {job.step}: the process ended", retryable=True)
            out.append(job.job_id)
        return out

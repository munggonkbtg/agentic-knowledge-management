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
import logging
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from depgraph.clients.envcheck import check_llm, check_neo4j
from depgraph.core.config import Config
from depgraph.core.errors import SetupError
from depgraph.core.files import iter_jsonl, now_utc
from depgraph.graph.schemas import UploadAs, VersionRecord
from depgraph.graph.versions import load_version_records
from depgraph.ingest.dataset import load_spec
from depgraph.upload import execute as steps
from depgraph.upload import jobs as jobs_mod
from depgraph.upload import recovery
from depgraph.upload.execute import NeedsDecision as NeedsDecision  # re-exported: callers import them from here
from depgraph.upload.execute import StageFailed as StageFailed
from depgraph.upload.jobs import (
    ROLLBACK_STEP,
    Confirmation,
    DeleteEntry,
    Job,
    JobFile,
    KBState,
    SensitiveOverride,
    job_seq,
    kb_guard,
    list_jobs,
    load_job,
    load_state,
    new_job_id,
    require_idle,
    transition,
)
from depgraph.upload.match import Library, find_matches
from depgraph.upload.plan import PlanDelete, PlanFile, PlanResult, plan_upload
from depgraph.upload.purge import PurgeReport, check_purgeable
from depgraph.upload.runner import (
    RunStage,
)
from depgraph.upload.store import (
    KBPaths,
    UploadRejected,
    check_content,
    check_note,
    docs_sha256,
    normalize_dest_path,
    normalize_filename,
    stage_bytes,
)
from depgraph.upload.versions import (
    current_by_doc,
    init,
)

log = logging.getLogger("depgraph_upload")

MB = 1024 * 1024

UPLOAD_STEPS = ("commit", "g0", "g1", "g2", "prune", "g5", "finish")
DEPENDS_STEPS = ("g3", "g4", "g5", "finish")
PURGE_STEPS = ("purge", "g1", "g5", "finish")  # g1: the Version node shows the purge (decision 101)
STEPS = {"upload": UPLOAD_STEPS, "depends": DEPENDS_STEPS, "purge": PURGE_STEPS}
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
            raise UploadRejected(f"job {job_id} cannot be rolled back: {recovery.purged_text(self, job)}", status=409)
        later = [
            j
            for j in self.jobs()
            if job_seq(j.job_id) > job_seq(job_id) and j.snapshot_taken and j.status not in ("rolled_back", "cancelled")
        ]
        if later:
            raise UploadRejected(f"job {later[-1].job_id} came after this one; roll that back first", status=409)
        missing = recovery.rollback_data_missing(self, job)
        if missing:
            raise UploadRejected(
                f"job {job_id} cannot be rolled back: its {missing} was removed (upload.keep_snapshots)", status=409
            )
        return job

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
        jobs_mod.save_job(self.kb, job)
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
        jobs_mod.save_job(self.kb, job)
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
        jobs_mod.save_job(self.kb, job)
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
        jobs_mod.save_job(self.kb, job)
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
        jobs_mod.save_job(self.kb, job)
        return job

    @_serial
    def remove_delete(self, job_id: str, dest_path: str) -> Job:
        job = self._editable(job_id)
        path = normalize_dest_path(dest_path)
        if not any(d.dest_path == path for d in job.deletes):
            raise UploadRejected(f"{path} is not deleted in this job", status=404)
        job.deletes = [d for d in job.deletes if d.dest_path != path]
        jobs_mod.save_job(self.kb, job)
        return job

    @_serial
    def remove_file(self, job_id: str, file_id: str) -> Job:
        job = self._editable(job_id)
        job.file(file_id)
        job.files = [f for f in job.files if f.file_id != file_id]
        self.kb.job(job_id).incoming_file(file_id).unlink(missing_ok=True)
        jobs_mod.save_job(self.kb, job)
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
        jobs_mod.save_job(self.kb, job)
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
            jobs_mod.save_job(self.kb, job)
            steps.drop_copies(self, job_id)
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
        jobs_mod.save_job(self.kb, job)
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
            return steps.purge_find(self, doc_id, order, reason.strip(), self.kb.kb / "purge_dry_run")[0]
        require_idle(self.kb)
        self._require_neo4j()
        now = now_utc()
        purge = {"doc_id": doc_id, "order": order, "reason": reason.strip()}
        job = Job(job_id=new_job_id(self.kb), kind="purge", status="queued", created_at=now, updated_at=now,
                  run_id=self.cfg.run_id, purge=purge)  # fmt: skip
        jobs_mod.save_job(self.kb, job)
        return steps.execute_job(self, job)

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
        jobs_mod.save_job(self.kb, job)
        return job

    def decide(self, job_id: str, choice: str) -> Job:
        """For a job in needs_decision: `load` the DEPENDS edges G4 wrote (run G5), or `rollback`."""
        job = self.check_decide(job_id, choice)
        if choice == "rollback":
            return self.rollback(job_id)
        job.decision = {**(job.decision or {}), "choice": "load", "decided_at": now_utc()}
        job.step = "g5"
        jobs_mod.save_job(self.kb, job)
        return steps.execute_job(self, job)

    def run(self, job_id: str) -> Job:
        """Run a queued (or failed: retry) upload job from its current step. Raises StageFailed on a failed step."""
        job = self.job(job_id)
        if job.status not in ("queued", "failed"):
            raise UploadRejected(f"job {job_id} is {job.status}; only a queued or failed job runs", status=409)
        if job.step == ROLLBACK_STEP:
            raise UploadRejected(f"job {job_id} stopped while rolling back; roll it back again", status=409)
        return steps.execute_job(self, job)

    def retry(self, job_id: str) -> Job:
        self.check_retry(job_id)
        return self.run(job_id)

    # ---------------------------------------------------------------- steps

    # ---------------------------------------------------------------- cancel, rollback, recovery

    @_serial
    def cancel(self, job_id: str) -> Job:
        self.job(job_id)  # 404 for an unknown id, before the guard
        with kb_guard(self.kb):  # QA-009: the worker sets `running` under the same guard, so one of the two wins
            job = self.job(job_id)
            if job.status not in ("draft", "planned", "queued"):
                raise UploadRejected(f"job {job_id} is {job.status}; it cannot be cancelled (roll it back)", status=409)
            transition(job, "cancelled")
            jobs_mod.save_job(self.kb, job)
        steps.drop_copies(self, job_id)
        return job

    def rollback(self, job_id: str) -> Job:
        """Undo a job: docs/, versions file, state.json and the run folder as before it; Neo4j reloaded if G5 ran."""
        return recovery.rollback(self, job_id)

    def recover(self) -> list[str]:
        """Jobs left `running` by a process that ended: undo a half-done commit, mark them failed (retry or roll
        back), knowledge base stale. Returns their ids."""
        return recovery.recover(self)

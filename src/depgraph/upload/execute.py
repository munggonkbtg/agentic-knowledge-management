"""Running a queued job step by step: the lock, the snapshot, each stage as a subprocess, the checks on what a
stage wrote, and how a job finishes or fails. `UploadService` calls these; each takes the service first."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from depgraph.core.config import CHECKPOINT_MIN_EDGES_PER_SECTION as CHECKPOINT_THRESHOLD
from depgraph.core.errors import CheckFailed
from depgraph.core.files import changed_files, now_utc
from depgraph.core.layout import RunLayout
from depgraph.core.runrecord import wrong_stage_files
from depgraph.graph.versions import load_version_records
from depgraph.ingest.corpus import wrong_g1_files
from depgraph.upload import diff as graph_diff
from depgraph.upload import jobs as jobs_mod  # always call jobs_mod.x / runner_mod.x: crash tests patch these modules
from depgraph.upload import runner as runner_mod
from depgraph.upload.jobs import (
    FINISHED,
    TRANSITIONS,
    Job,
    JobFile,
    Progress,
    StageRecord,
    kb_guard,
    load_job,
    load_state,
    release_lock,
    require_idle,
    save_state,
    transition,
)
from depgraph.upload.plan import PlanResult
from depgraph.upload.purge import PurgeReport, find, remove, scrub_judgements
from depgraph.upload.runner import (
    RunStage,
    brief,
    outcome,
    snapshot_files,
    subprocess_runner,
)
from depgraph.upload.store import (
    CommitItem,
    UploadRejected,
    backup_file,
    commit_files,
    docs_sha256,
    restore_file,
    restore_files,
)
from depgraph.upload.versions import (
    VersionChange,
    VersionDelete,
    add_versions,
    current_by_doc,
    delete_versions,
    write_records,
)

if TYPE_CHECKING:
    from depgraph.upload.service import UploadService

log = logging.getLogger("depgraph_upload")

UPLOAD_STEPS = ("commit", "g0", "g1", "g2", "prune", "g5", "finish")
DEPENDS_STEPS = ("g3", "g4", "g5", "finish")
PURGE_STEPS = ("purge", "g1", "g5", "finish")  # g1: the Version node shows the purge
STEPS = {"upload": UPLOAD_STEPS, "depends": DEPENDS_STEPS, "purge": PURGE_STEPS}
STAGE_STATS = {"g1": "g1_structural", "g2": "g2_related", "g3": "g3_depends_within", "g4": "g4_depends_cross"}
STAGE_ARGS = {"g0": ["--no-env"]}  # preflight checks Neo4j itself; the LLM server may be off
VERSIONS_BACKUP, STATE_BACKUP = "versions.jsonl", "state.json"
SECTION_LISTS = ("sections_added", "sections_changed", "sections_removed")


class StageFailed(Exception):
    """A step that failed; the job is already saved as failed."""

    def __init__(self, job: Job):
        super().__init__(job.error)
        self.job = job


class NeedsDecision(StageFailed):
    """G4 ended with exit code 4: the job waits in needs_decision for `decide load` or `decide rollback`."""


def execute_job(svc: UploadService, job: Job) -> Job:
    """Run a job from `job.step` (or its first step) to the end, under the lock."""
    job_id = job.job_id
    try:
        state = load_state(svc.kb)
        if state.kb_state in ("updating", "stale") and state.last_job != job_id:
            require_idle(svc.kb)  # another job is running or waits to be retried / rolled back
        jobs_mod.acquire_lock(svc.kb, job_id)
    except UploadRejected as e:
        # it never started: say so in the job (the API worker only logs), leave the lock and state.json to
        # whoever holds them, and let it be retried (a queued job has no other way forward)
        job.error, job.retryable, job.progress = f"not started: {e}", True, None
        if job.status == "queued":
            transition(job, "failed")
        jobs_mod.save_job(svc.kb, job)
        raise StageFailed(job) from e
    steps = STEPS[job.kind]
    with kb_guard(svc.kb):  # QA-009: `running` is on disk before the backup and snapshot, or the cancel won
        cancelled = load_job(svc.kb, job_id).status == "cancelled"
        if not cancelled:
            transition(job, "running")
            job.error, job.retryable = None, False
            jobs_mod.save_job(svc.kb, job)
    if cancelled:
        release_lock(svc.kb, job_id)  # (takes the guard itself)
        return load_job(svc.kb, job_id)
    try:
        jp = svc.kb.job(job_id)
        if not job.snapshot_taken and job.kind != "purge":  # a purge cannot be rolled back
            backup_file(jp.backup, STATE_BACKUP, svc.kb.state)
            if job.kind == "upload":
                backup_file(jp.backup, VERSIONS_BACKUP, svc.kb.versions)
                runner_mod.snapshot_output(svc.cfg.out_dir, jp.snapshot)
            else:
                snapshot_files(depends_outputs(svc), svc.cfg.out_dir, jp.snapshot)
            job.snapshot_taken = True
        state = load_state(svc.kb)
        state.kb_state, state.last_job = "updating", job_id
        save_state(svc.kb, state)
        start = steps.index(job.step) if job.step in steps else 0
        for step in steps[start:]:
            job.step = step
            jobs_mod.save_job(svc.kb, job)
            do_step(svc, job, step)
    except StageFailed:
        raise
    except Exception as e:
        # a refusal (docs/ changed since the plan, ...) comes back the same on every retry
        fail(svc, job, f"{job.step}: {e}", retryable=not isinstance(e, UploadRejected))
        raise StageFailed(job) from e
    return job


def stage_runner(svc: UploadService, job: Job) -> RunStage:
    return svc._run_stage or subprocess_runner(svc.cfg.config_file, job.job_id)


def run_stage(svc: UploadService, job: Job, stage: str) -> None:
    jp = svc.kb.job(job.job_id)

    def on_progress(tag: str, done: int, total: int) -> None:
        job.progress = Progress(stage=stage, done=done, total=total)
        jobs_mod.save_job(svc.kb, job)

    job.progress = Progress(stage=stage)
    jobs_mod.save_job(svc.kb, job)
    log = jp.logs / f"{stage}.log"
    if log.exists():  # a retry keeps the earlier attempt's log
        log.replace(log.with_name(f"{stage}.{len([s for s in job.stages if s.stage == stage])}.log"))
    before = stats_written(svc, stage)
    res = stage_runner(svc, job)(stage, STAGE_ARGS.get(stage, []), log, on_progress)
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
        check_files(svc, stage, before)
    if asks:
        needs_decision(svc, job)
    if res.exit_code != 0:
        kind = outcome(res.exit_code)
        fail(svc, job, f"{stage} exited with code {res.exit_code}: {last_line}", retryable=kind == "retry")
        raise StageFailed(job)
    jobs_mod.save_job(svc.kb, job)


def stats_written(svc: UploadService, stage: str) -> tuple[int, int] | None:
    """Which stats file the stage has now: each run of G2, G3 and G4 replaces it."""
    path = svc.cfg.layout.stats(STAGE_STATS.get(stage, stage))
    return (path.stat().st_mtime_ns, path.stat().st_ino) if path.exists() else None


def check_files(svc: UploadService, stage: str, before: tuple[int, int] | None) -> None:
    """A stage can say exit 0 and leave wrong files (QA CR-08). Found here, before G5,
    Neo4j still has the old graph. Raises CheckFailed."""
    if stage not in STAGE_STATS:
        return
    wrong = wrong_g1_files(svc.cfg) if stage == "g1" else wrong_stage_files(svc.cfg, STAGE_STATS[stage])
    if stage != "g1" and stats_written(svc, stage) == before:  # G1 may skip: its files already match
        wrong.append("the stage wrote no new results")
    for earlier, name in STAGE_STATS.items():  # a retry reads damaged input and records it as its own
        if earlier == stage:
            break
        # a run made before the hashes were kept has none; only the outputs: a purge rewrites nodes.jsonl after G2
        wrong += changed_files(svc.cfg.layout.root, read_stats(svc, name).get("outputs_sha256", {}))
    if wrong:
        raise CheckFailed(f"STOP: files are not what the stages wrote: {', '.join(dict.fromkeys(wrong))}")


def needs_decision(svc: UploadService, job: Job) -> None:
    """G4's checkpoint failed: keep its files, stop before G5, and let a person decide."""
    g4 = read_stats(svc, "g4_depends_cross")
    checkpoint = g4.get("post_g4_checkpoint") or {}
    job.decision = {
        "reason": "post-G4 checkpoint: fewer cross-document DEPENDS per section than the threshold",
        "edges_per_section": checkpoint.get("value", g4.get("edges_per_section")),
        "threshold": CHECKPOINT_THRESHOLD,
        "edges": g4.get("edges"),
        "sections": g4.get("sections"),
        "llm": llm_summary(svc),
    }
    job.step = "g5"
    job.error = f"g4 checkpoint: {job.decision['edges_per_section']} edges per section < {CHECKPOINT_THRESHOLD}"
    job.progress = None
    transition(job, "needs_decision")
    jobs_mod.save_job(svc.kb, job)
    state = load_state(svc.kb)
    state.kb_state, state.last_job = "stale", job.job_id
    save_state(svc.kb, state)
    release_lock(svc.kb, job.job_id)
    raise NeedsDecision(job)


def read_stats(svc: UploadService, name: str) -> dict[str, Any]:
    path = svc.cfg.layout.stats(name)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def llm_summary(svc: UploadService) -> dict[str, Any]:
    """LLM calls of this round's G3 and G4 (calls, cache hits, new calls, seconds per call)."""
    g3, g4 = read_stats(svc, "g3_depends_within"), read_stats(svc, "g4_depends_cross")
    steps = {"g3": g3, "g4_def_use": g4.get("def_use") or {}, "g4_counterfactual": g4.get("counterfactual") or {}}
    keys = ("calls", "cache_hits", "new_calls", "seconds_per_call_mean")
    out: dict[str, Any] = {k: {x: v.get(x) for x in keys} for k, v in steps.items() if v}
    counted = ("calls", "cache_hits", "new_calls")
    out["total"] = {x: sum(int(v.get(x) or 0) for v in steps.values()) for x in counted}
    return out


def depends_outputs(svc: UploadService) -> list[Path]:
    """Every file G3 and G4 write in the run folder (a DEPENDS round snapshots and restores these)."""
    lay = svc.cfg.layout
    return [
        lay.edges_depends_within,
        lay.depends_within_judgements,
        lay.depends_within_unsure,
        lay.depends_within_partial,
        lay.def_use,
        lay.candidates,
        lay.edges_depends_cross,
        lay.depends_cross_judgements,
        lay.depends_cross_unsure,
        lay.stats("g3_depends_within"),
        lay.stats("g4_depends_cross"),
        lay.running("g3"),  # a rollback removes a marker the round left
        lay.running("g4"),
    ]


def do_step(svc: UploadService, job: Job, step: str) -> None:
    if step == "commit":
        commit_job_files(svc, job)
    elif step == "purge":
        purge_step(svc, job)
    elif step in ("g0", "g1", "g2", "g3", "g4"):
        run_stage(svc, job, step)
    elif step == "prune":
        prune(svc, job)
    elif step == "g5":
        job.reached_g5 = True  # G5 deletes this run's nodes first: from here a rollback must reload
        run_stage(svc, job, "g5")
    elif step == "finish":
        finish(svc, job)


def commit_job_files(svc: UploadService, job: Job) -> None:
    if job.committed:
        return
    plan = PlanResult.model_validate(job.plan)
    jp = svc.kb.job(job.job_id)
    records = load_version_records(svc.kb.versions)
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
    if docs_sha256(svc.kb.docs) != plan.docs_sha256:
        raise UploadRejected("docs/ changed since the plan; roll back this job and plan again", status=409)
    created = now_utc()
    try:
        gone = {d.dest_path: current[d.doc_id].order for d in plan.deletes}
        result = commit_files(svc.kb, jp.backup, items, created, gone)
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
                note=version_note(job, plan, files[p.file_id]),
            )
            for p in plan.committable()
        ]
        deleted = [
            VersionDelete(doc_id=d.doc_id, history_path=result.history_paths[d.dest_path], reason=d.reason,
                          replaced_by=d.replaced_by)
            for d in plan.deletes
        ]  # fmt: skip
        records = delete_versions(records, deleted, job.job_id, created)
        write_records(svc.kb.versions, add_versions(records, changes, job.job_id, created))
    except BaseException:
        restore_files(svc.kb, jp.backup)
        restore_file(jp.backup, VERSIONS_BACKUP, svc.kb.versions)
        raise
    job.commit = result.model_dump(mode="json")
    job.committed = True
    jobs_mod.save_job(svc.kb, job)


def prune(svc: UploadService, job: Job) -> None:
    lay = svc.cfg.layout
    before = RunLayout(svc.kb.job(job.job_id).snapshot / "run")
    d = graph_diff.node_diff(before.nodes, lay.nodes)
    dropped = graph_diff.prune_depends(lay, d.touched_sections)
    state = load_state(svc.kb)
    pending = (set(state.pending_sections) | set(d.sections_added) | set(d.sections_changed)) - set(d.sections_removed)
    state.pending_sections = sorted(pending)
    save_state(svc.kb, state)
    job.diff = {"changes": d.model_dump(), "depends_dropped": dropped}
    jobs_mod.save_job(svc.kb, job)


def finish(svc: UploadService, job: Job) -> None:
    lay = svc.cfg.layout
    state = load_state(svc.kb)
    if job.kind == "upload":
        before = RunLayout(svc.kb.job(job.job_id).snapshot / "run")
        d = graph_diff.node_diff(before.nodes, lay.nodes)
        job.diff = graph_diff.summary(before, lay, d, (job.diff or {}).get("depends_dropped", {}))
    elif job.kind == "depends":
        snap = svc.kb.job(job.job_id).snapshot / "files"
        files = graph_diff.depends_files(lay)
        job.diff = {
            "depends_before": graph_diff.edge_counts(lay, [snap / lay.rel(f) for f in files]),
            "depends_after": graph_diff.edge_counts(lay, files),
            "pending_sections_judged": len(state.pending_sections),
            "llm": llm_summary(svc),
        }
        state.pending_sections = []  # cleared only when the round succeeded
    state.kb_state = "depends_pending" if state.pending_sections else "in_sync"
    state.last_job = job.job_id
    save_state(svc.kb, state)
    transition(job, "succeeded")
    job.step = None
    jobs_mod.save_job(svc.kb, job)
    release_lock(svc.kb, job.job_id)
    try:
        cleanup(svc, job)
    except Exception:  # housekeeping: the job and the graph are already done, so it must not fail the job
        log.exception("cleanup after job %s failed", job.job_id)


def fail(svc: UploadService, job: Job, error: str, retryable: bool) -> None:
    job.error, job.retryable = error, retryable
    job.progress = None
    if "failed" in TRANSITIONS[job.status]:  # running, or a rollback of a succeeded / needs_decision job
        transition(job, "failed")
    jobs_mod.save_job(svc.kb, job)
    state = load_state(svc.kb)
    state.kb_state, state.last_job = "stale", job.job_id
    save_state(svc.kb, state)
    release_lock(svc.kb, job.job_id)


def drop_copies(svc: UploadService, job_id: str) -> None:
    """The uploaded bytes and the preview of a job that will never commit (cancelled, or refused)."""
    jp = svc.kb.job(job_id)
    shutil.rmtree(jp.incoming, ignore_errors=True)
    shutil.rmtree(jp.preview, ignore_errors=True)


def cleanup(svc: UploadService, job: Job) -> None:
    """Remove the preview; the previews of jobs planned before this one and never committed (their plan is out
    of date now: back to draft, QA-011); and snapshot/ + backup/ of finished or failed jobs beyond
    `upload.keep_snapshots`."""
    shutil.rmtree(svc.kb.job(job.job_id).preview, ignore_errors=True)
    jobs = svc.jobs()  # newest first
    older = jobs[[j.job_id for j in jobs].index(job.job_id) + 1 :]
    for old in older if job.kind == "upload" else []:  # a DEPENDS round leaves docs/, so plans stay valid
        if old.status != "planned":
            continue
        with svc._edits:  # read again under the API's edit lock, or an edit made since `jobs()` is lost
            old = svc.job(old.job_id)
            if old.status != "planned":
                continue
            transition(old, "draft")
            old.plan = None
            jobs_mod.save_job(svc.kb, old)
        shutil.rmtree(svc.kb.job(old.job_id).preview, ignore_errors=True)
    done = [j for j in jobs if (j.status in FINISHED or j.status == "failed") and j.snapshot_taken]
    for old in done[svc.cfg.upload.keep_snapshots :]:
        jp = svc.kb.job(old.job_id)
        shutil.rmtree(jp.snapshot, ignore_errors=True)
        shutil.rmtree(jp.backup, ignore_errors=True)


def purge_find(
    svc: UploadService, doc_id: str, order: int, reason: str, work: Path
) -> tuple[PurgeReport, Any, Any, Any]:
    records = load_version_records(svc.kb.versions)
    v = next(r for r in records if r.doc_id == doc_id and r.order == order)
    oldest_first = list(reversed(svc.jobs()))
    return find(svc.kb, svc.cfg, records, oldest_first, v, doc_id.removeprefix(svc.id_prefix), reason, work)


def purge_step(svc: UploadService, job: Job) -> None:
    p = job.purge or {}
    doc_id, order, reason = p["doc_id"], p["order"], p["reason"]
    records = load_version_records(svc.kb.versions)
    v = next(r for r in records if r.doc_id == doc_id and r.order == order)
    if not v.purged_by_job:  # a retry after this step finished finds it done
        report, paths, llm, emb = purge_find(svc, doc_id, order, reason, svc.kb.job(job.job_id).preview)
        key = f"{doc_id}@{order}"
        for jid in report.jobs:  # marked first: from here no rollback can restore what is being removed
            carrier = svc.job(jid)
            if key not in carrier.purged_versions:
                carrier.purged_versions.append(key)
                jobs_mod.save_job(svc.kb, carrier)
        remove(svc.cfg.paths.cache, paths, llm, emb)
        scrub_judgements(svc.kb, svc.cfg, doc_id, svc.jobs(), write=True)
        purged = v.model_copy(update={"purged_at": now_utc(), "purge_reason": reason, "purged_by_job": job.job_id,
                                      "heading_path": [], "sections_added": [], "sections_changed": [],
                                      "sections_removed": []})  # fmt: skip
        write_records(svc.kb.versions, [purged if r is v else r for r in records])
        job.diff = report.model_copy(update={"executed": True}).model_dump(mode="json")
    jobs_mod.save_job(svc.kb, job)


def version_note(job: Job, plan: PlanResult, f: JobFile) -> str | None:
    """Why a person let this file through (scan override, reviews), kept in the version record so it outlives the
    job folder."""
    notes = []
    if o := f.override:
        notes.append(f"sensitive-data override ({', '.join(o.kinds)}, {o.at}): {o.reason}")
    rules = [r.rule for r in plan.reviews if r.file_id in (None, f.file_id)]
    if rules and (c := job.confirmation):
        notes.append(f"confirmed ({', '.join(rules)}, {c.at}): {c.reason}")
    return "; ".join(notes) or None

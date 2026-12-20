"""Undoing jobs: rollback of a finished or failed job, and recovery of jobs a process left running. Each function
takes the `UploadService` first."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from depgraph.core.files import now_utc
from depgraph.graph.schemas import VersionRecord
from depgraph.graph.versions import load_version_records
from depgraph.upload import execute
from depgraph.upload import jobs as jobs_mod  # always call jobs_mod.x / runner_mod.x: crash tests patch these modules
from depgraph.upload import runner as runner_mod
from depgraph.upload.execute import SECTION_LISTS, STATE_BACKUP, VERSIONS_BACKUP, StageFailed
from depgraph.upload.jobs import (
    ROLLBACK_STEP,
    Job,
    StageRecord,
    interrupted_jobs,
    job_seq,
    load_state,
    release_lock,
    save_state,
    transition,
)
from depgraph.upload.runner import (
    brief,
    restore_files_snapshot,
)
from depgraph.upload.store import (
    UploadRejected,
    read_backup_manifest,
    restore_file,
    restore_files,
)
from depgraph.upload.versions import (
    write_records,
)

if TYPE_CHECKING:
    from depgraph.upload.service import UploadService


def purged_text(svc: UploadService, job: Job) -> str:
    by_key = {f"{r.doc_id}@{r.order}": r for r in load_version_records(svc.kb.versions)}
    return (
        "; ".join(
            f"version {r.order} of {r.doc_id} was purged on {r.purged_at} (reason: {r.purge_reason})"
            for r in (by_key[k] for k in job.purged_versions if k in by_key)
        )
        or f"it held a purged version ({', '.join(job.purged_versions)})"
    )


def rollback_data_missing(svc: UploadService, job: Job) -> str | None:
    """What a rollback of `job` needs that is no longer on disk (old snapshots are pruned by _cleanup)."""
    jp = svc.kb.job(job.job_id)
    if job.committed and read_backup_manifest(jp.backup) is None:
        return "backup of docs/"
    if job.snapshot_taken:
        marker = jp.snapshot / ("taken.json" if job.kind == "upload" else "files.json")
        if not marker.exists():
            return "snapshot of the run folder"
    return None


def keep_purge_marks(svc: UploadService, job: Job) -> bool:
    """Put the marks of purges made after `job` into its backup of the versions file, before that is restored
    (so a crash in between loses nothing). Returns whether there are any."""
    purged = {
        (r.doc_id, r.order): r
        for r in load_version_records(svc.kb.versions)
        if r.purged_by_job and job_seq(r.purged_by_job) > job_seq(job.job_id)
    }
    if purged:
        saved = svc.kb.job(job.job_id).backup / "kb" / VERSIONS_BACKUP
        old = load_version_records(saved)
        # only the marks: `is_current` and the other fields are those of the time before the job
        write_records(saved, [with_purge(r, purged.get((r.doc_id, r.order))) for r in old])
    return bool(purged)


def stage_for_rollback(svc: UploadService, job: Job, stage: str) -> None:
    jp = svc.kb.job(job.job_id)
    res = execute.stage_runner(svc, job)(stage, [], jp.logs / f"{stage}_rollback.log", lambda *_: None)
    job.stages.append(StageRecord(stage=f"{stage}_rollback", exit_code=res.exit_code, seconds=res.seconds,
                                  summary=brief(res.summary)))  # fmt: skip
    if res.exit_code != 0:
        job.step = ROLLBACK_STEP
        execute.fail(svc, job, f"rollback: {stage} exited with code {res.exit_code}; roll back again", retryable=False)
        raise StageFailed(job)


def with_purge(r: VersionRecord, purged: VersionRecord | None) -> VersionRecord:
    if purged is None:
        return r
    marks = ("purged_at", "purge_reason", "purged_by_job", "heading_path", *SECTION_LISTS)
    return r.model_copy(update={k: getattr(purged, k) for k in marks})


def rollback(svc: UploadService, job_id: str) -> Job:
    """Undo a job: docs/, versions file, state.json and the run folder as before it; Neo4j reloaded if G5 ran."""
    job = svc.check_rollback(job_id)
    try:
        jobs_mod.acquire_lock(svc.kb, job_id)
    except UploadRejected as e:
        # QA-002: the API worker only logs; the job is what the panel reads (as execute_job does for a retry)
        job.error = f"rollback not started ({now_utc()}): {e}"  # the time: a second refusal reads differently
        jobs_mod.save_job(svc.kb, job)
        raise
    jp = svc.kb.job(job_id)
    job.step = ROLLBACK_STEP  # QA-001: written before any file is touched, so recover() can flag a crash
    jobs_mod.save_job(svc.kb, job)
    try:
        purged_since = False
        if job.committed:
            purged_since = keep_purge_marks(svc, job)
            restore_files(svc.kb, jp.backup)
            restore_file(jp.backup, VERSIONS_BACKUP, svc.kb.versions)
        if job.snapshot_taken and job.kind == "upload":
            runner_mod.restore_output(jp.snapshot, svc.cfg.out_dir)
        elif job.snapshot_taken:
            restore_files_snapshot(jp.snapshot, svc.cfg.out_dir)
        restore_file(jp.backup, STATE_BACKUP, svc.kb.state)
        if purged_since:  # the restored run folder still has the Version nodes from before the purge
            stage_for_rollback(svc, job, "g1")
        if job.reached_g5:  # the job stays as it is until G5 has loaded the old graph again
            stage_for_rollback(svc, job, "g5")
    except StageFailed:
        raise
    except Exception as e:
        job.step = ROLLBACK_STEP
        execute.fail(svc, job, f"rollback: {e}; roll back again", retryable=False)
        raise StageFailed(job) from e
    job.committed = False
    transition(job, "rolled_back")
    job.step, job.error = None, None
    jobs_mod.save_job(svc.kb, job)
    state = load_state(svc.kb)
    state.last_job = job_id
    save_state(svc.kb, state)
    release_lock(svc.kb, job_id)
    shutil.rmtree(jp.preview, ignore_errors=True)
    return job


def recover(svc: UploadService) -> list[str]:
    """Jobs left `running` by a process that ended: undo a half-done commit, mark them failed (retry or roll
    back), knowledge base stale. Returns their ids."""
    out = []
    for job in interrupted_jobs(svc.kb):
        jp = svc.kb.job(job.job_id)
        if job.step == ROLLBACK_STEP:  # some files may be restored, others not: only a new rollback finishes it
            execute.fail(svc, job, "interrupted during rollback: the process ended; roll back again", retryable=False)
            out.append(job.job_id)
            continue
        if job.step == "commit" and not job.committed:
            restore_files(svc.kb, jp.backup)
            restore_file(jp.backup, VERSIONS_BACKUP, svc.kb.versions)
        execute.fail(svc, job, f"interrupted during {job.step}: the process ended", retryable=True)
        out.append(job.job_id)
    return out

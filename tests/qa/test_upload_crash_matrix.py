"""A2 / I6 / I7: kill the work at each boundary, start a new UploadService (its constructor runs recover()), then
check what retry and rollback do. A crash is KeyboardInterrupt or SystemExit (they bypass `except Exception`), and
"the process ended" is simulated by pointing LOCK at a pid that does not exist."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from typing import Any

import pytest

from depgraph_upload import jobs, store
from depgraph_upload import runner as runner_mod
from depgraph_upload import service as service_mod
from depgraph_upload.service import StageFailed, UploadService
from depgraph_upload.store import UploadRejected
from qa.harness import NEW_PAGE, NEW_SETUP, SETUP, kb_picture, make_service, queue_upload

TWO = {SETUP: (NEW_SETUP, "existing_knowledge_update"), "guide/scale.md": (NEW_PAGE, "new_knowledge")}
DEAD_PID = 0x3FFFFFF0  # no such process on Windows or Unix


def process_died(svc: UploadService) -> None:
    """The process that held the lock is gone: LOCK still names the job, with a pid nobody has."""
    held = jobs.read_lock(svc.kb)
    if held is not None:
        svc.kb.lock.write_text(held.model_copy(update={"pid": DEAD_PID}).model_dump_json(), encoding="utf-8")


def restart(svc: UploadService, runner: Any) -> UploadService:
    process_died(svc)
    return make_service(svc.cfg, runner)


def boom_after(fn: Callable[..., Any], exc: BaseException, calls: int = 1) -> Callable[..., Any]:
    """`fn`, raising `exc` instead of running on call number `calls`."""
    n = {"i": 0}

    def wrapped(*a: Any, **k: Any) -> Any:
        n["i"] += 1
        if n["i"] == calls:
            raise exc
        return fn(*a, **k)

    return wrapped


# ---------------------------------------------------------------- crashes during the upload round


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), SystemExit(1)])
def test_crash_between_two_files_of_the_commit_is_undone_and_retry_completes(upload_env, monkeypatch, exc):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    before = kb_picture(svc)
    job_id = queue_upload(svc, TWO)
    # the 3rd _copy_atomic: backup of setup.md (1), history of setup.md (2), then the first docs/ write... crash
    monkeypatch.setattr(store, "_copy_atomic", boom_after(store._copy_atomic, exc, calls=3))
    with pytest.raises(type(exc)):
        svc.run(job_id)
    assert kb_picture(svc)["docs"] == before["docs"]  # commit_files restores on BaseException
    monkeypatch.undo()
    svc2 = restart(svc, runner)
    assert svc2.job(job_id).status == "failed" and svc2.state().kb_state == "stale"
    job = svc2.retry(job_id)
    assert job.status == "succeeded"


def test_crash_after_versions_written_before_committed_saved_is_undone_on_restart(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    before = kb_picture(svc)
    job_id = queue_upload(svc, TWO)
    real_save = service_mod.save_job

    def save(kb: Any, job: Any) -> None:
        if job.committed and job.step == "commit":
            raise KeyboardInterrupt  # docs/ and versions.jsonl are new, job.json still says committed: false
        real_save(kb, job)

    monkeypatch.setattr(service_mod, "save_job", save)
    with pytest.raises(KeyboardInterrupt):
        svc.run(job_id)
    monkeypatch.undo()
    svc2 = restart(svc, runner)
    pic = kb_picture(svc2)
    assert pic["docs"] == before["docs"] and pic["kb"] == before["kb"]  # recover() undid the commit
    assert svc2.retry(job_id).status == "succeeded"


def test_crash_while_copying_the_snapshot_then_retry(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    job_id = queue_upload(svc, TWO)
    monkeypatch.setattr(runner_mod.shutil, "copytree", boom_after(shutil.copytree, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        svc.run(job_id)
    monkeypatch.undo()
    svc2 = restart(svc, runner)
    job = svc2.job(job_id)
    # decision 111: `running` is saved before the snapshot, so recover() flags the job (before: still queued);
    # nothing outside the job folder changed yet, so a retry takes the snapshot again and finishes
    assert svc2.recovered == [job_id] and job.status == "failed" and job.retryable and not job.snapshot_taken
    assert svc2.retry(job_id).status == "succeeded"


@pytest.mark.parametrize("stage", ["g1", "g2", "g5"])
def test_crash_inside_a_stage_is_recovered_as_failed_and_retried(upload_env, stage):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    job_id = queue_upload(svc, TWO)

    def die() -> None:
        runner.before.pop(stage)
        raise KeyboardInterrupt

    runner.before[stage] = die
    with pytest.raises(KeyboardInterrupt):
        svc.run(job_id)
    svc2 = restart(svc, runner)
    assert svc2.job(job_id).status == "failed" and svc2.job(job_id).step == stage
    assert svc2.retry(job_id).status == "succeeded"


# ---------------------------------------------------------------- crashes during rollback


def _succeeded(svc: UploadService) -> tuple[str, dict[str, Any]]:
    before = kb_picture(svc)
    job_id = queue_upload(svc, TWO)
    svc.run(job_id)
    return job_id, before


def test_crash_in_rollback_after_docs_restored_blocks_new_jobs(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """docs/ and versions.jsonl are back to the old state, the run folder and state.json are not. Correct: a new
    service sees a knowledge base that is not idle (stale), so no new job can be planned on the mix."""
    svc, runner = upload_env
    job_id, _ = _succeeded(svc)
    monkeypatch.setattr(service_mod, "restore_output", boom_after(runner_mod.restore_output, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        svc.rollback(job_id)
    monkeypatch.undo()
    svc2 = restart(svc, runner)
    with pytest.raises(UploadRejected):
        svc2.create()


def test_crash_in_rollback_is_flagged_and_a_second_rollback_finishes_it(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """QA-001 (decision 107). Before: the job stayed `succeeded`, kb_state in_sync, docs/ older than the run folder,
    and a new job could be created on the mix."""
    svc, runner = upload_env
    job_id, before = _succeeded(svc)
    monkeypatch.setattr(service_mod, "restore_output", boom_after(runner_mod.restore_output, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        svc.rollback(job_id)
    monkeypatch.undo()
    svc2 = restart(svc, runner)
    assert svc2.recovered == [job_id]
    job = svc2.job(job_id)
    assert job.status == "failed" and job.step == "rollback" and "roll back again" in (job.error or "")
    assert svc2.state().kb_state == "stale"
    with pytest.raises(UploadRejected, match="roll it back again"):
        svc2.retry(job_id)  # only a rollback finishes it
    assert svc2.rollback(job_id).status == "rolled_back"  # restore is idempotent
    assert kb_picture(svc2) == before


def test_exception_in_rollback_marks_failed_and_stale(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """Refutes the Exception half of QA-001: an ordinary error is caught, the job is failed at `rollback`."""
    svc, runner = upload_env
    job_id, before = _succeeded(svc)
    monkeypatch.setattr(service_mod, "restore_output", boom_after(runner_mod.restore_output, OSError("disk")))
    with pytest.raises(StageFailed):
        svc.rollback(job_id)
    monkeypatch.undo()
    assert svc.job(job_id).status == "failed" and svc.state().kb_state == "stale"
    with pytest.raises(UploadRejected):
        svc.create()
    assert svc.rollback(job_id).status == "rolled_back"
    assert kb_picture(svc) == before


def test_crash_between_rmtree_and_copytree_of_restore_output(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    job_id, before = _succeeded(svc)
    monkeypatch.setattr(runner_mod.shutil, "copytree", boom_after(shutil.copytree, KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        svc.rollback(job_id)
    monkeypatch.undo()
    assert not svc.cfg.out_dir.exists()  # the run folder is gone until a rollback runs again
    svc2 = restart(svc, runner)
    assert svc2.rollback(job_id).status == "rolled_back"
    assert kb_picture(svc2) == before

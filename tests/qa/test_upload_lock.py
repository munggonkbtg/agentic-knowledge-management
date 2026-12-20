"""A7 / A8 / I3 / I5: the pid lock and two writers of one job file."""

from __future__ import annotations

import contextlib
import os
import threading

import pytest

from depgraph.upload import jobs
from depgraph.upload import service as service_mod
from depgraph.upload.store import UploadRejected
from qa.harness import NEW_SETUP, SETUP, make_service, queue_upload


def _crash_mid_run(svc, runner) -> str:  # type: ignore[no-untyped-def]
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})

    def die() -> None:
        runner.before.pop("g2")
        raise KeyboardInterrupt

    runner.before["g2"] = die
    with pytest.raises(KeyboardInterrupt):
        svc.run(job_id)
    return job_id


def _lock_pid(svc, pid: int) -> None:  # type: ignore[no-untyped-def]
    held = jobs.read_lock(svc.kb)
    assert held is not None
    # a start time that cannot match: `ps -o lstart` counts whole seconds, and `uv run` starts pytest in the same one
    update = {"pid": pid, "pid_started": f"not {held.pid_started}"}
    svc.kb.lock.write_text(held.model_copy(update=update).model_dump_json(), encoding="utf-8")


def test_a_lock_whose_pid_was_reused_after_a_restart_has_a_way_out(upload_env):  # type: ignore[no-untyped-def]
    """After a reboot the dead job's pid belongs to some other live program. Correct: some command (retry,
    rollback, recover) gets the knowledge base out without deleting LOCK by hand."""
    svc, runner = upload_env
    job_id = _crash_mid_run(svc, runner)
    _lock_pid(svc, os.getppid())  # alive, and not this job's process
    svc2 = make_service(svc.cfg, runner)
    ways_out = []
    for action in (lambda: svc2.retry(job_id), lambda: svc2.rollback(job_id), svc2.create):
        try:
            action()
            ways_out.append(True)
        except UploadRejected:
            ways_out.append(False)
    assert any(ways_out)


def test_a_reused_pid_is_seen_as_dead_and_the_job_recovered(upload_env):  # type: ignore[no-untyped-def]
    """QA-008 (decision 110). Before: the job stayed running, kb_state updating, and every command was refused."""
    svc, runner = upload_env
    job_id = _crash_mid_run(svc, runner)
    _lock_pid(svc, os.getppid())  # alive, but started at another time than the process that took the lock
    svc2 = make_service(svc.cfg, runner)
    assert svc2.recovered == [job_id]
    assert svc2.job(job_id).status == "failed"
    assert svc2.retry(job_id).status == "succeeded"


def test_a_lock_without_a_start_time_still_counts_a_live_pid_as_holding_it(upload_env):  # type: ignore[no-untyped-def]
    """A lock written before decision 110 has no start time: the pid alone decides, as before."""
    svc, runner = upload_env
    job_id = _crash_mid_run(svc, runner)
    held = jobs.read_lock(svc.kb)
    assert held is not None and held.pid_started is not None
    svc.kb.lock.write_text(held.model_copy(update={"pid": os.getppid(), "pid_started": None}).model_dump_json(),
                           encoding="utf-8")  # fmt: skip
    svc2 = make_service(svc.cfg, runner)
    assert svc2.recovered == [] and svc2.job(job_id).status == "running"


def test_cancel_of_a_job_the_worker_has_started_is_not_lost(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """Between acquire_lock and the first save_job of `_execute` (backup, whole run-folder copy) job.json still
    says queued, so `cancel` (another API thread, or the CLI) succeeds; the worker then saves `running` over it."""
    svc, runner = upload_env
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    real_snapshot = service_mod.snapshot_output
    cancelled = {}

    def snapshot(out_dir, snap):  # type: ignore[no-untyped-def]
        cancelled["status"] = svc.cancel(job_id).status
        real_snapshot(out_dir, snap)

    monkeypatch.setattr(service_mod, "snapshot_output", snapshot)
    with contextlib.suppress(Exception):
        svc.run(job_id)
    final = svc.job(job_id).status
    # correct: either the cancel is refused, or the job really stops cancelled
    assert cancelled.get("status") != "cancelled" or final == "cancelled"


def test_a_cancel_just_before_the_worker_starts_wins_and_nothing_runs(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """QA-009 (decision 111), the other order: the cancel lands after the worker took the lock."""
    svc, _ = upload_env
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    real_acquire = service_mod.acquire_lock

    def acquire(kb, jid):  # type: ignore[no-untyped-def]
        real_acquire(kb, jid)
        svc.cancel(job_id)

    monkeypatch.setattr(service_mod, "acquire_lock", acquire)
    assert svc.run(job_id).status == "cancelled"
    assert jobs.read_lock(svc.kb) is None and not svc.kb.job(job_id).snapshot.exists()
    assert svc.job(job_id).status == "cancelled" and svc.state().kb_state == "in_sync"


def test_two_writers_share_one_temp_name(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """A8: every writer of job.json uses `job.json.tmp`. A second writer that opens the temp file while the first
    is between write and os.replace makes the first writer's replace fail or publish the second one's bytes."""
    from depgraph.upload import store

    svc, _ = upload_env
    job = svc.create()
    target = svc.kb.job(job.job_id).job_file
    seen = []
    real_replace = store.replace_file

    def replace(tmp, dst):  # type: ignore[no-untyped-def]
        seen.append(tmp.name)
        real_replace(tmp, dst)

    monkeypatch.setattr(store, "replace_file", replace)
    jobs.save_job(svc.kb, job)
    jobs.save_job(svc.kb, job)
    assert seen == ["job.json.tmp", "job.json.tmp"] and target.exists()


def test_a_cancel_during_the_commit_checks_is_not_lost(upload_env):  # type: ignore[no-untyped-def]
    """Decision 130. Before: commit wrote `queued` over `cancelled`, and the job failed on its removed files."""
    svc, _ = upload_env
    job = svc.create().job_id
    f = svc.add_file(job, "setup.md", NEW_SETUP.encode())
    svc.update_file(job, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    svc.plan(job)
    cancel = threading.Thread(target=svc.cancel, args=(job,))

    def slow_check(_cfg):  # type: ignore[no-untyped-def]
        cancel.start()
        cancel.join(0.3)  # time enough to cancel, were it not waiting for the commit
        return {"ok": True}

    svc._neo4j_check = slow_check
    svc.commit(job, "test")
    cancel.join(10)
    assert svc.job(job).status == "cancelled"
    svc.create()  # nothing is stuck

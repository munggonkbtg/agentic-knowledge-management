"""depgraph.upload.jobs and .runner: state machine, ids, lock, state.json; progress lines, exit codes, a real stage
subprocess, snapshots, and the `depgraph` CLI's warning while an upload holds the lock."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from depgraph.pipeline import common
from depgraph.pipeline.cli import main as depgraph_main
from depgraph.upload import jobs
from depgraph.upload.runner import (
    JOB_ENV,
    outcome,
    parse_progress,
    restore_files_snapshot,
    restore_output,
    snapshot_files,
    snapshot_output,
    subprocess_runner,
)
from depgraph.upload.store import KBPaths, UploadRejected


@pytest.fixture
def kb(tmp_path: Path) -> KBPaths:
    return KBPaths(dataset_root=tmp_path / "ds", versions=tmp_path / "ds" / "_kb" / "versions.jsonl")


def job(kb: KBPaths, status: str = "draft") -> jobs.Job:
    j = jobs.Job(job_id=jobs.new_job_id(kb), kind="upload", created_at="t", updated_at="t", run_id="r")
    j.status = status  # type: ignore[assignment]
    jobs.save_job(kb, j)
    return j


# ---------------------------------------------------------------- jobs


def test_job_ids_count_up_and_sort_by_sequence(kb: KBPaths):
    t = datetime(2026, 12, 9, 3, 40, tzinfo=UTC)
    assert jobs.new_job_id(kb, t) == "20261209T034000Z-0001"
    job(kb)  # 0002
    # decision 109: every call takes a number (the first one reserved 0001 although no job.json was saved)
    assert jobs.new_job_id(kb, t).endswith("-0003")
    assert (kb.kb / jobs.JOB_SEQ).read_text(encoding="utf-8") == "3"
    assert [j.job_id for j in jobs.list_jobs(kb)] == [jobs.list_jobs(kb)[0].job_id]


def test_transitions_follow_the_table(kb: KBPaths):
    j = job(kb)
    for to in ("planned", "queued", "running", "failed", "running", "succeeded", "rolled_back"):
        jobs.transition(j, to)  # type: ignore[arg-type]
    with pytest.raises(UploadRejected) as e:
        jobs.transition(j, "running")
    assert e.value.status == 409
    with pytest.raises(UploadRejected):
        jobs.transition(job(kb), "running")  # a draft must be planned first


def test_load_job_refuses_odd_ids(kb: KBPaths):
    with pytest.raises(UploadRejected) as e:
        jobs.load_job(kb, "../../etc")
    assert e.value.status == 404


def test_lock_is_exclusive_and_released_by_its_job_only(kb: KBPaths):
    jobs.acquire_lock(kb, "a")
    with pytest.raises(UploadRejected) as e:
        jobs.acquire_lock(kb, "b")
    assert e.value.status == 409
    jobs.release_lock(kb, "b")
    assert jobs.read_lock(kb).job_id == "a"  # type: ignore[union-attr]
    jobs.acquire_lock(kb, "a")  # the same job takes it again (retry)
    jobs.release_lock(kb, "a")
    assert not kb.lock.exists()


def test_a_lock_of_the_same_job_held_by_another_live_process_is_refused(kb: KBPaths):
    other = jobs.LockInfo(job_id="a", pid=os.getppid(), created_at="t")  # the parent process is alive
    kb.kb.mkdir(parents=True, exist_ok=True)
    kb.lock.write_text(other.model_dump_json(), encoding="utf-8")
    with pytest.raises(UploadRejected) as e:
        jobs.acquire_lock(kb, "a")
    assert e.value.status == 409 and jobs.read_lock(kb).pid == os.getppid()  # type: ignore[union-attr]


def test_concurrent_takeovers_of_a_stale_lock_leave_one_holder(kb: KBPaths):
    import threading

    kb.kb.mkdir(parents=True, exist_ok=True)
    kb.lock.write_text(jobs.LockInfo(job_id="dead", pid=999_999_999, created_at="t").model_dump_json(), "utf-8")
    won: list[str] = []
    errors: list[BaseException] = []
    n = 3  # msvcrt.locking retries in 1 s steps (10 tries): more threads only make the test slow and flaky
    start = threading.Barrier(n)

    def take(name: str) -> None:
        start.wait()
        try:
            jobs.acquire_lock(kb, name)
            won.append(name)
        except UploadRejected:
            pass
        except BaseException as e:  # noqa: BLE001 - a thread's error would otherwise be lost
            errors.append(e)

    threads = [threading.Thread(target=take, args=(f"j{i}",)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(won) == 1 and jobs.read_lock(kb).job_id == won[0]  # type: ignore[union-attr]


def test_pid_alive():
    assert jobs.pid_alive(os.getpid()) and not jobs.pid_alive(-1) and not jobs.pid_alive(999_999_999)


def test_state_blocks_new_jobs_while_updating_or_stale(kb: KBPaths):
    assert jobs.require_idle(kb).kb_state == "in_sync"
    for name in ("updating", "stale"):
        jobs.save_state(kb, jobs.KBState(kb_state=name, last_job="j"))  # type: ignore[arg-type]
        with pytest.raises(UploadRejected):
            jobs.require_idle(kb)
    jobs.save_state(kb, jobs.KBState(kb_state="depends_pending", pending_sections=["b", "a", "a"]))
    assert jobs.require_idle(kb).pending_sections == ["a", "b"]


def test_interrupted_jobs_are_running_jobs_without_a_live_lock(kb: KBPaths):
    gone, alive = job(kb, "running"), job(kb, "running")
    jobs.acquire_lock(kb, alive.job_id)
    assert [j.job_id for j in jobs.interrupted_jobs(kb)] == [gone.job_id]


# ---------------------------------------------------------------- runner


def test_progress_lines_from_shared_common_are_parsed(caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.INFO, logger="depgraph"):
        common.progress("g3", 7, 7, time.perf_counter(), "yes 2, ")
    line = caplog.records[-1].getMessage()
    assert parse_progress(line) == ("g3", 7, 7)
    assert parse_progress("[g4-defuse] 10/200 calls, 3s") == ("g4-defuse", 10, 200)
    assert parse_progress("no progress here") is None


def test_exit_code_outcomes():
    assert [outcome(c) for c in (0, 2, 3, 4, 1)] == ["ok", "retry", "check", "decision", "check"]


def test_real_stage_subprocess_logs_stderr_and_returns_its_code(make_config, tmp_path: Path):
    cfg = make_config(dataset={"root": str(tmp_path / "ds")})
    run = subprocess_runner(cfg.config_file, "20261209T000000Z-0001")
    log = tmp_path / "job" / "logs" / "g3.log"
    res = run("g3", [], log, lambda *a: None)
    assert res.exit_code == 2 and "run g1 first" in res.stderr_tail
    assert "run g1 first" in log.read_text(encoding="utf-8") and res.summary == {}


def test_snapshot_and_restore_of_the_run_folder(tmp_path: Path):
    out, snap = tmp_path / "output" / "run", tmp_path / "snap"
    (out / "stats").mkdir(parents=True)
    (out / "nodes.jsonl").write_text("old\n", encoding="utf-8")
    snapshot_output(out, snap)
    (out / "nodes.jsonl").write_text("new\n", encoding="utf-8")
    (out / "extra.jsonl").write_text("x", encoding="utf-8")
    restore_output(snap, out)
    assert (out / "nodes.jsonl").read_text(encoding="utf-8") == "old\n" and not (out / "extra.jsonl").exists()

    missing, snap2 = tmp_path / "output" / "none", tmp_path / "snap2"
    snapshot_output(missing, snap2)
    missing.mkdir()
    restore_output(snap2, missing)
    assert not missing.exists()


def test_snapshot_of_some_files(tmp_path: Path):
    root = tmp_path / "run"
    root.mkdir()
    a, b = root / "a.jsonl", root / "b.jsonl"
    a.write_text("a", encoding="utf-8")
    snapshot_files([a, b], root, tmp_path / "snap")
    a.write_text("changed", encoding="utf-8")
    b.write_text("new", encoding="utf-8")
    restore_files_snapshot(tmp_path / "snap", root)
    assert a.read_text(encoding="utf-8") == "a" and not b.exists()


# ---------------------------------------------------------------- the depgraph CLI and the lock


def test_depgraph_cli_warns_when_an_upload_holds_the_lock(make_config, tmp_path, capsys, monkeypatch):  # type: ignore[no-untyped-def]
    cfg = make_config(dataset={"root": str(tmp_path / "ds")})
    lock = tmp_path / "ds" / "_kb" / "LOCK"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"job_id": "j", "pid": 1, "created_at": "t"}), encoding="utf-8")
    args = ["--config", str(cfg.config_file), "g3"]
    assert depgraph_main(args) == 2  # it still runs (and stops for its own reason)
    assert "an upload job holds" in capsys.readouterr().err
    monkeypatch.setenv(JOB_ENV, "j")
    depgraph_main(args)
    assert "an upload job holds" not in capsys.readouterr().err

"""A3: work that runs on the API's worker thread. A refusal raised inside the thread (UploadRejected: the lock is held
by another live process, e.g. the CLI) is only logged; does the job file say anything the client can show?"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from depgraph.upload import jobs  # noqa: E402
from depgraph.viewer.app import create_app  # noqa: E402
from depgraph.viewer.settings import Settings  # noqa: E402
from regression.harness import NEW_SETUP, SETUP, queue_upload  # noqa: E402

BASE = "http://127.0.0.1:8765"


class NoGraph:
    pass


@pytest.fixture
def api(upload_env, tmp_path: Path):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    app = create_app(Settings(static_dir=tmp_path / "none"), repository=NoGraph(), upload_service=svc)  # type: ignore[arg-type]
    with TestClient(app, base_url=BASE) as client:
        yield client, svc, app.state.upload_worker


def _lock_held_by_another_live_process(svc) -> None:  # type: ignore[no-untyped-def]
    info = jobs.LockInfo(job_id="20000101T000000Z-9999", pid=os.getppid(), created_at="x")  # the parent is alive
    svc.kb.lock.parent.mkdir(parents=True, exist_ok=True)
    svc.kb.lock.write_text(info.model_dump_json(), encoding="utf-8")


def test_rollback_refused_inside_the_worker_is_reported_in_the_job(api):  # type: ignore[no-untyped-def]
    client, svc, worker = api
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(job_id)
    _lock_held_by_another_live_process(svc)
    r = client.post(f"/api/uploads/{job_id}/rollback")
    assert r.status_code == 202 and r.json()["status"] == "succeeded"  # the panel now polls while it stays so
    worker.wait()
    job = client.get(f"/api/uploads/{job_id}").json()
    # correct: the client can tell the rollback did not happen (an error, or a status other than the one it follows)
    assert job["error"] or job["status"] != "succeeded"


def test_rollback_refused_inside_the_worker_leaves_the_files_and_says_why(api):  # type: ignore[no-untyped-def]
    """QA-002 (decision 108). Before: the job was unchanged and only the server log said "unexpected error"."""
    client, svc, worker = api
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(job_id)
    before = client.get(f"/api/uploads/{job_id}").json()
    _lock_held_by_another_live_process(svc)
    client.post(f"/api/uploads/{job_id}/rollback")
    worker.wait()
    after = client.get(f"/api/uploads/{job_id}").json()
    assert (after["status"], after["step"]) == (before["status"], before["step"])  # nothing was rolled back
    assert after["error"].startswith("rollback not started") and "busy" in after["error"]


def test_retry_refused_inside_the_worker_is_written_to_the_job(api):  # type: ignore[no-untyped-def]
    """Refutes A3 for retry: _execute catches the refusal and writes `not started: ...` into the job."""
    client, svc, worker = api
    svc_runner_fail = {SETUP: (NEW_SETUP, "existing_knowledge_update")}
    job_id = queue_upload(svc, svc_runner_fail)
    svc._run_stage.codes["g2"] = [2]  # type: ignore[union-attr]
    with pytest.raises(Exception):  # noqa: B017 - StageFailed
        svc.run(job_id)
    _lock_held_by_another_live_process(svc)
    client.post(f"/api/uploads/{job_id}/retry")
    worker.wait()
    job = client.get(f"/api/uploads/{job_id}").json()
    assert job["status"] == "failed" and job["error"].startswith("not started:")

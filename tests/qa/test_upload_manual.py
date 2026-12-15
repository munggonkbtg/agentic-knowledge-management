"""A9: manual interference with docs/ or _kb/ (a junior "fixes" something by hand)."""

from __future__ import annotations

import pytest

from depgraph_upload.service import StageFailed
from depgraph_upload.store import UploadRejected
from qa.harness import NEW_PAGE, NEW_SETUP, SETUP, kb_picture, queue_upload


def _hand_edit_readme(svc) -> None:  # type: ignore[no-untyped-def]
    p = svc.kb.docs / "README.md"
    p.write_text(p.read_text(encoding="utf-8") + "\nA line added by hand.\n", encoding="utf-8")


def test_a_hand_edit_is_caught_at_plan(upload_env):  # type: ignore[no-untyped-def]
    """Refutes the first half of A9: plan compares docs/ with the corpus manifest and refuses."""
    svc, _ = upload_env
    _hand_edit_readme(svc)
    job = svc.create()
    f = svc.add_file(job.job_id, "scale.md", NEW_PAGE.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path="guide/scale.md")
    with pytest.raises(UploadRejected, match="run `depgraph g0` and plan again"):
        svc.plan(job.job_id)


def _follow_the_advice(svc, runner) -> str:  # type: ignore[no-untyped-def]
    _hand_edit_readme(svc)
    assert runner("g0", ["--no-env"], svc.kb.kb / "g0.log", None).exit_code == 0  # "run depgraph g0"
    return queue_upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})  # "and plan again": accepted


@pytest.mark.xfail(strict=True, reason="QA-010")
def test_following_the_hand_edit_advice_leads_to_a_working_upload(upload_env):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    job_id = _follow_the_advice(svc, runner)
    assert svc.run(job_id).status == "succeeded"


def test_following_the_hand_edit_advice_fails_at_g1_and_again_after_rollback(upload_env):  # type: ignore[no-untyped-def]
    """Evidence for QA-010: after g0 the plan passes, G1's version check fails (README's current version no longer
    matches docs/), rollback keeps the hand edit, the next upload fails the same way. What does get out (re-upload
    the hand-edited file as an update of itself, which records it as a version) is said nowhere."""
    svc, runner = upload_env
    job_id = _follow_the_advice(svc, runner)
    with pytest.raises(StageFailed):
        svc.run(job_id)
    job = svc.job(job_id)
    assert job.step == "g1" and job.status == "failed"
    print("ERROR SHOWN TO THE USER:", job.error)
    svc.rollback(job_id)
    job2 = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    with pytest.raises(StageFailed):
        svc.run(job2)
    assert svc.job(job2).step == "g1"
    svc.rollback(job2)
    same = (svc.kb.docs / "README.md").read_text(encoding="utf-8")
    j3 = queue_upload(svc, {"README.md": (same, "existing_knowledge_update")})  # the undocumented way out
    assert svc.run(j3).status == "succeeded"


def test_deleting_state_json_lifts_the_stale_block(upload_env):  # type: ignore[no-untyped-def]
    """A failed job blocks new jobs (stale). Deleting state.json by hand reads as in_sync and lets a new job run
    on top of the failed one; the failed job can then no longer be rolled back (a later job exists)."""
    svc, runner = upload_env
    runner.codes["g2"] = [3]
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    with pytest.raises(StageFailed):
        svc.run(job_id)
    svc.kb.state.unlink()
    second = queue_upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})
    assert svc.run(second).status == "succeeded"
    with pytest.raises(UploadRejected):
        svc.check_rollback(job_id)
    assert svc.job(job_id).status == "failed"  # left failed for ever unless `second` is rolled back first
    assert kb_picture(svc)["state"]["kb_state"] in ("in_sync", "depends_pending")

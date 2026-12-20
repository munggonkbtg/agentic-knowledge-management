"""A9: manual interference with docs/ or _kb/ (a junior "fixes" something by hand)."""

from __future__ import annotations

import pytest

from depgraph.upload.service import StageFailed
from depgraph.upload.store import UploadRejected
from regression.harness import NEW_PAGE, NEW_SETUP, SETUP, kb_picture, queue_upload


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
    # decision 112: the message names the file and the way out (before: "run `depgraph g0` and plan again")
    with pytest.raises(
        UploadRejected, match=r"README\.md \(edited by hand\?\)\. .* run `depgraph g0`, then add the file"
    ):
        svc.plan(job.job_id)


def test_following_the_hand_edit_advice_leads_to_a_working_upload(upload_env):  # type: ignore[no-untyped-def]
    """QA-010 (decision 112): run g0, then add the hand-edited page to the job as an update of itself."""
    svc, runner = upload_env
    _hand_edit_readme(svc)
    assert runner("g0", ["--no-env"], svc.kb.kb / "g0.log", None).exit_code == 0
    edited = (svc.kb.docs / "README.md").read_text(encoding="utf-8")
    job_id = queue_upload(
        svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge"), "README.md": (edited, "existing_knowledge_update")}
    )
    assert svc.run(job_id).status == "succeeded"
    second = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    assert svc.run(second).status == "succeeded"  # later uploads work too


def test_the_old_advice_is_refused_at_plan_naming_the_file(upload_env):  # type: ignore[no-untyped-def]
    """Before decision 112: after g0 the plan passed and G1 failed on this and every later upload ("g1 exited
    with code 3"), and rollback did not help."""
    svc, runner = upload_env
    _hand_edit_readme(svc)
    assert runner("g0", ["--no-env"], svc.kb.kb / "g0.log", None).exit_code == 0
    with pytest.raises(UploadRejected, match=r"README\.md in docs/ no longer match.* add the file to this job"):
        queue_upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})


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

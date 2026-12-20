"""Decision 97 (D2): a person's per-file override of the scan, with a reason, recorded in the job."""

from __future__ import annotations

import json

import pytest

from depgraph.upload.cli import main as upload_main
from depgraph.upload.store import UploadRejected
from depgraph.upload.versions import load_version_records
from regression.harness import NEW_SETUP, SETUP

FAKE = "qa.person" + "@" + "example.org"
FLAGGED = NEW_SETUP + f"\nContact {FAKE}.\n"


def _planned(svc, text: str = FLAGGED) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    job = svc.create()
    f = svc.add_file(job.job_id, "setup.md", text.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    svc.plan(job.job_id)
    return job.job_id, f.file_id


def test_a_flagged_file_commits_only_after_an_override_with_a_reason(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id, fid = _planned(svc)
    warning = " ".join(svc.job(job_id).plan["warnings"])  # type: ignore[index]
    assert f"depgraph-upload override <job_id> {fid}" in warning
    with pytest.raises(UploadRejected, match="needs a reason"):
        svc.override_file(job_id, fid, "   ")
    f = svc.override_file(job_id, fid, "team mailbox, public on the website")
    assert f.override is not None and f.override.kinds == ["email_address"] and f.override.at
    assert svc.job(job_id).status == "draft"  # the plan is made again after an override
    svc.plan(job_id)
    svc.run(svc.commit(job_id, "test").job_id)
    current = [r for r in load_version_records(svc.kb.versions) if r.doc_id.endswith("setup.md") and r.is_current]
    note = current[0].note
    assert note and "team mailbox, public on the website" in note and "email_address" in note and FAKE not in note


def test_replacing_the_bytes_clears_the_override(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id, fid = _planned(svc)
    svc.override_file(job_id, fid, "false alarm")
    f = svc.add_file(job_id, "setup.md", (FLAGGED + "\nMore.\n").encode(), file_id=fid)
    assert f.override is None and f.dest_path == SETUP
    svc.plan(job_id)
    with pytest.raises(UploadRejected, match="remove secrets"):
        svc.commit(job_id)


def test_a_refused_commit_cancels_the_job_and_removes_its_copies(upload_env):  # type: ignore[no-untyped-def]
    """QA-020 first half: the text the user was told to remove does not stay in incoming/ or preview/."""
    svc, _ = upload_env
    job_id, _ = _planned(svc)
    jp = svc.kb.job(job_id)
    assert jp.incoming.exists() and jp.preview.exists()
    with pytest.raises(UploadRejected, match=f"Job {job_id} is cancelled") as e:
        svc.commit(job_id)
    assert e.value.status == 422 and FAKE not in str(e.value)
    assert svc.job(job_id).status == "cancelled" and not jp.incoming.exists() and not jp.preview.exists()
    assert svc.state().kb_state == "in_sync" and svc.create()  # nothing else is blocked


def test_cancel_removes_the_uploaded_bytes(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id, _ = _planned(svc, NEW_SETUP)
    svc.cancel(job_id)
    assert not svc.kb.job(job_id).incoming.exists() and not svc.kb.job(job_id).preview.exists()


def test_an_unflagged_file_has_nothing_to_override(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id, fid = _planned(svc, NEW_SETUP)
    with pytest.raises(UploadRejected, match="nothing to override"):
        svc.override_file(job_id, fid, "why not")


def test_versions_without_a_note_keep_their_bytes(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    assert all("note" not in json.loads(line) for line in svc.kb.versions.read_text(encoding="utf-8").splitlines())


def test_override_from_the_cli(upload_env, capsys):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id, fid = _planned(svc)
    code = upload_main(["--config", str(svc.cfg.config_file), "override", job_id, fid, "--reason", "false alarm"])
    assert code == 0 and json.loads(capsys.readouterr().out)["override"]["reason"] == "false alarm"

"""E1: where an uploaded personal value stays (fake values built at run time)."""

from __future__ import annotations

from pathlib import Path

import pytest

from depgraph_upload.store import UploadRejected
from qa.harness import NEW_SETUP, SETUP, queue_upload
from qa.test_pii_scanner import TID


def holders(root: Path, needle: bytes) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and needle in p.read_bytes())


def test_a_blocked_upload_leaves_the_value_in_the_job_folder(upload_env, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Commit refuses a flagged file (422), but the planned job keeps incoming/ and preview/ copies; nothing removes
    an abandoned planned job (QA-011), so the value the user was told to remove stays on disk."""
    svc, _ = upload_env
    fake = "qa.person" + "@" + "example.org"
    with pytest.raises(UploadRejected, match="remove secrets or personal data first"):
        queue_upload(svc, {SETUP: (NEW_SETUP + f"\nContact {fake}.\n", "existing_knowledge_update")})
    found = holders(tmp_path, fake.encode())
    assert found and all("/_kb/jobs/" in "/" + p for p in found), found


def test_a_value_the_scan_misses_stays_in_history_after_the_fix(upload_env, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Evidence for QA-020: a personal value that reaches docs/ (here: a Thai ID the scan now catches, let through
    by a mistaken override, decision 97; before QA-019 it was a value the scan missed) stays in _kb/history/ after
    the page is fixed (every version is kept for rollback) and in the job folders; no command removes one value
    everywhere. Once a DEPENDS round / G5 ran it is also in cache/llm.sqlite request_json and Neo4j."""
    svc, _ = upload_env
    spaced = f"{TID[0]} {TID[1:5]} {TID[5:10]} {TID[10:12]} {TID[12]}"
    job = svc.create()
    f = svc.add_file(job.job_id, "setup.md", (NEW_SETUP + f"\nCard {spaced}.\n").encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    svc.override_file(job.job_id, f.file_id, "mistaken override")
    svc.plan(job.job_id)
    svc.run(svc.commit(job.job_id).job_id)
    svc.run(queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")}))
    assert spaced not in (svc.kb.docs / SETUP).read_text(encoding="utf-8")
    found = holders(tmp_path, spaced.encode())
    assert any("/_kb/history/" in "/" + p for p in found), found

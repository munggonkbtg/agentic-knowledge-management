"""A11: what stays on disk per job. `_cleanup` runs only after a success and prunes snapshot/ + backup/ of finished
jobs beyond keep_snapshots; previews of jobs never committed, snapshots of failed jobs and job folders stay."""

from __future__ import annotations

import pytest

from depgraph_upload.service import StageFailed
from qa.harness import NEW_PAGE, NEW_SETUP, SETUP, queue_upload


def _size(p) -> int:  # type: ignore[no-untyped-def]
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0


@pytest.mark.xfail(strict=True, reason="QA-011")
def test_preview_of_an_abandoned_job_is_removed_when_a_later_job_finishes(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    abandoned = svc.create()
    f = svc.add_file(abandoned.job_id, "x.md", NEW_PAGE.encode())
    svc.update_file(abandoned.job_id, f.file_id, upload_as="new_knowledge", dest_path="guide/x.md")
    svc.plan(abandoned.job_id)  # planned, then the browser tab is closed
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    # the abandoned job blocks nothing, but its full preview (docs copy + ingest) stays
    svc.run(job_id)
    assert not svc.kb.job(abandoned.job_id).preview.exists()


def test_what_each_job_leaves_on_disk(upload_env, capsys):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    docs, run = _size(svc.kb.docs), _size(svc.cfg.out_dir)
    ok = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(ok)
    runner.codes["g2"] = [3]
    bad = queue_upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})
    with pytest.raises(StageFailed):
        svc.run(bad)
    sizes = {}
    for jid in (ok, bad):
        jp = svc.kb.job(jid)
        sizes[jid] = {k: _size(getattr(jp, k)) for k in ("preview", "snapshot", "backup", "incoming", "logs")}
    with capsys.disabled():
        print(f"\nA11 docs={docs} run={run} per job: {sizes}")
    assert sizes[ok]["preview"] == 0 and sizes[ok]["snapshot"] >= run * 0.9  # success: preview gone, snapshot kept
    assert sizes[bad]["preview"] > docs and sizes[bad]["snapshot"] >= run * 0.9  # failed: both kept until rollback

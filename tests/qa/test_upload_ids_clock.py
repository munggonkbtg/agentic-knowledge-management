"""A6 / I9: job ids are `<UTC time>-<4-digit sequence>`, ordered as strings, sequence read without a lock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from depgraph.shared.files import sha256_file
from depgraph.shared.versions import load_version_records
from depgraph_upload import jobs
from depgraph_upload import service as service_mod
from depgraph_upload.store import UploadRejected
from qa.harness import SETUP, kb_picture, make_service, queue_upload

V2 = "---\ntitle: Setup\n---\n\nVersion two of the setup page.\n\n## Install\n\nRun installer two.\n"
V3 = "---\ntitle: Setup\n---\n\nVersion three of the setup page.\n\n## Install\n\nRun installer three.\n"


class Clock:
    """Stands in for jobs.datetime: now() returns whatever the test sets."""

    t = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)

    @classmethod
    def now(cls, tz: object = None) -> datetime:
        return cls.t


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> type[Clock]:
    monkeypatch.setattr(jobs, "datetime", Clock)
    Clock.t = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
    return Clock


@pytest.mark.xfail(strict=True, reason="QA-005")
def test_rollback_of_an_earlier_job_is_refused_after_the_clock_moved_back(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    first = queue_upload(svc, {SETUP: (V2, "existing_knowledge_update")})
    svc.run(first)
    clock.t -= timedelta(hours=1)  # NTP correction, DST bug, a laptop with a wrong clock
    second = queue_upload(svc, {SETUP: (V3, "existing_knowledge_update")})
    svc.run(second)
    with pytest.raises(UploadRejected):
        svc.check_rollback(first)  # correct: `second` came after it and still stands


def test_clock_moved_back_lets_an_old_rollback_erase_a_newer_version(upload_env, clock):  # type: ignore[no-untyped-def]
    """Evidence for QA-005: rolling back the first job puts docs/ and versions.jsonl back to before it, so the
    second job's version vanishes from docs/ and from the versions file while the job still says succeeded."""
    svc, _ = upload_env
    first = queue_upload(svc, {SETUP: (V2, "existing_knowledge_update")})
    svc.run(first)
    clock.t -= timedelta(hours=1)
    second = queue_upload(svc, {SETUP: (V3, "existing_knowledge_update")})
    svc.run(second)
    assert second < first  # string order now disagrees with creation order
    assert [j.job_id for j in svc.jobs()][0] == first  # "newest first" lists the older job first
    svc.rollback(first)
    text = (svc.kb.docs / SETUP).read_text(encoding="utf-8")
    assert "three" not in text and "two" not in text  # V3 is gone from docs/
    assert svc.job(second).status == "succeeded"
    current = [r for r in load_version_records(svc.kb.versions) if r.doc_id.endswith(SETUP) and r.is_current]
    assert [r.order for r in current] == [1]  # the version records of both jobs are gone


@pytest.mark.xfail(strict=True, reason="QA-006")
def test_two_processes_creating_a_job_in_the_same_second_get_two_jobs(upload_env, clock, monkeypatch):  # type: ignore[no-untyped-def]
    """CLI and viewer are two processes with two `_edits` locks; `new_job_id` reads the sequence, `save_job`
    creates the folder later. B runs between A's read and A's write."""
    svc_a, runner = upload_env
    svc_b = make_service(svc_a.cfg, runner)
    real_save = jobs.save_job
    made_b: list[str] = []

    def save(kb, job):  # type: ignore[no-untyped-def]
        if not made_b:
            made_b.append("")  # once only (svc_b.create saves through this too)
            made_b[0] = svc_b.create().job_id
        real_save(kb, job)

    monkeypatch.setattr(service_mod, "save_job", save)
    a = svc_a.create()
    assert a.job_id != made_b[0]


@pytest.mark.xfail(strict=True, reason="QA-007")
def test_job_number_10000_is_a_valid_job(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    (svc.kb.jobs / "20261215T110000Z-9999").mkdir(parents=True)
    job = svc.create()
    assert svc.job(job.job_id).job_id == job.job_id  # today: "not a job id", and the next create reuses it


def test_job_number_10000_is_invisible_and_reused(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    (svc.kb.jobs / "20261215T110000Z-9999").mkdir(parents=True)
    job = svc.create()
    assert job.job_id.endswith("-10000")
    with pytest.raises(UploadRejected):
        svc.job(job.job_id)
    assert job.job_id not in [j.job_id for j in svc.jobs()]
    assert svc.create().job_id == job.job_id  # same second: the same id again, job.json overwritten


def test_versions_file_is_unchanged_by_rollback_order_when_the_clock_is_right(upload_env, clock):  # type: ignore[no-untyped-def]
    """Control: with a monotonic clock the later job blocks the earlier rollback."""
    svc, _ = upload_env
    before = kb_picture(svc)
    first = queue_upload(svc, {SETUP: (V2, "existing_knowledge_update")})
    svc.run(first)
    clock.t += timedelta(seconds=1)
    second = queue_upload(svc, {SETUP: (V3, "existing_knowledge_update")})
    svc.run(second)
    with pytest.raises(UploadRejected):
        svc.check_rollback(first)
    svc.rollback(second)
    svc.rollback(first)
    assert kb_picture(svc) == before
    assert sha256_file(svc.kb.versions)

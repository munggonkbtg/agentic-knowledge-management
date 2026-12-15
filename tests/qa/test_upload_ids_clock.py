"""A6 / I9: job ids are `<UTC time>-<4-digit sequence>`, ordered as strings, sequence read without a lock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from depgraph.shared.files import sha256_file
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


def test_rollback_of_an_earlier_job_is_refused_after_the_clock_moved_back(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    first = queue_upload(svc, {SETUP: (V2, "existing_knowledge_update")})
    svc.run(first)
    clock.t -= timedelta(hours=1)  # NTP correction, DST bug, a laptop with a wrong clock
    second = queue_upload(svc, {SETUP: (V3, "existing_knowledge_update")})
    svc.run(second)
    with pytest.raises(UploadRejected):
        svc.check_rollback(first)  # correct: `second` came after it and still stands


def test_jobs_are_ordered_by_sequence_when_the_clock_moved_back(upload_env, clock):  # type: ignore[no-untyped-def]
    """QA-005 (decision 109). Before: the second job sorted before the first, and rolling back the first erased
    the second job's version from docs/ and versions.jsonl while that job still said succeeded."""
    svc, _ = upload_env
    first = queue_upload(svc, {SETUP: (V2, "existing_knowledge_update")})
    svc.run(first)
    clock.t -= timedelta(hours=1)
    second = queue_upload(svc, {SETUP: (V3, "existing_knowledge_update")})
    svc.run(second)
    assert second < first  # the time part still says otherwise ...
    assert [j.job_id for j in svc.jobs()][:2] == [second, first]  # ... but newest first follows the sequence
    with pytest.raises(UploadRejected, match=f"job {second} came after this one"):
        svc.rollback(first)
    assert "three" in (svc.kb.docs / SETUP).read_text(encoding="utf-8")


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


def test_job_number_10000_is_a_valid_job(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    (svc.kb.jobs / "20261215T110000Z-9999").mkdir(parents=True)
    job = svc.create()
    assert svc.job(job.job_id).job_id == job.job_id  # today: "not a job id", and the next create reuses it


def test_job_number_10000_is_listed_and_not_reused(upload_env, clock):  # type: ignore[no-untyped-def]
    """QA-007 (decision 109). Before: job 10000 was "not a job id", missing from the list, and given out again."""
    svc, _ = upload_env
    (svc.kb.jobs / "20261215T110000Z-9999").mkdir(parents=True)
    job = svc.create()
    assert job.job_id.endswith("-10000")
    assert job.job_id in [j.job_id for j in svc.jobs()]
    assert svc.create().job_id.endswith("-10001")


def test_existing_four_digit_ids_still_load_and_the_counter_starts_after_them(upload_env, clock):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    old = svc.create().job_id
    (svc.kb.kb / jobs.JOB_SEQ).unlink()  # a knowledge base made before decision 109 has no counter file
    assert svc.job(old).job_id == old and old.endswith("-0001")
    assert svc.create().job_id.endswith("-0002")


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

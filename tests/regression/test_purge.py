"""Decision 101 (D1, QA-020): purge one stored version of a document from every copy this repository keeps."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from depgraph.clients.embedding import CACHE_FILE, CACHE_SCHEMA, cache_key
from depgraph.clients.llm import SCHEMA
from depgraph.upload.purge import PurgeReport
from depgraph.upload.service import StageFailed
from depgraph.upload.store import UploadRejected
from depgraph.upload.versions import load_version_records
from regression.harness import NEW_PAGE, NEW_SETUP, SETUP, queue_upload
from regression.test_pii_scanner import TID

SPACED = f"{TID[0]} {TID[1:5]} {TID[5:10]} {TID[10:12]} {TID[12]}"
LEAKED = NEW_SETUP + f"\nCard {SPACED} on file.\n"
LEAKED_SECTION = f"## Install\n\nRun the new installer.\n\nCard {SPACED} on file."  # the section as G0 cuts it


def holders(root: Path, needle: bytes) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and needle in p.read_bytes())


def _leak_then_fix(svc) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """Version 2 holds the value (let in by a mistaken override); version 3 is the corrected page."""
    job = svc.create()
    f = svc.add_file(job.job_id, "setup.md", LEAKED.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    svc.override_file(job.job_id, f.file_id, "mistaken override")
    svc.plan(job.job_id)
    svc.run(svc.commit(job.job_id, "test").job_id)
    fixed = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(fixed)
    return job.job_id, fixed


def _seed_caches(svc) -> None:  # type: ignore[no-untyped-def]
    """A G3-style LLM row and a G2 vector for the leaked section, and a row of text that stays."""
    cache = svc.cfg.paths.cache
    cache.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(cache / "llm.sqlite")
    db.executescript(SCHEMA)
    for key, text in (("leak", f"Section:\n## Install\n\nRun the new installer.\n\nCard {SPACED} on file."),
                      ("keep", "Section:\n## Install\n\nRun the new installer.")):  # fmt: skip
        req = {"messages": [{"role": "user", "content": text}]}
        row = (key, "p", "m", json.dumps(req, ensure_ascii=False), "{}", None, "{}", 1, 1, 0.1, "stop", "t")
        db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row)
    db.commit()
    db.close()
    db = sqlite3.connect(cache / CACHE_FILE)
    db.execute(CACHE_SCHEMA)
    for key in (cache_key(svc.cfg.embedding, LEAKED_SECTION), "unrelated"):
        db.execute("INSERT INTO vectors VALUES (?, 1, ?)", (key, b"\0\0\0\0"))
    db.commit()
    db.close()


def test_purge_removes_the_value_everywhere_and_blocks_rollback_across_it(upload_env, tmp_path: Path):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    leaked, fixed = _leak_then_fix(svc)
    _seed_caches(svc)
    found = holders(tmp_path, SPACED.encode())
    assert any("/_kb/history/" in "/" + p for p in found) and any("cache/llm.sqlite" in p for p in found), found

    with pytest.raises(UploadRejected, match="current one; upload the corrected page first"):
        svc.purge(SETUP, 3, "x")
    with pytest.raises(UploadRejected, match="needs a reason"):
        svc.purge(SETUP, 2, " ")

    dry = svc.purge(SETUP, 2, "a citizen ID was uploaded")
    assert isinstance(dry, PurgeReport) and not dry.executed
    assert dry.jobs == [leaked, fixed] and dry.llm_rows == 1 and dry.embedding_rows == 1 and dry.not_reachable
    assert any(p.startswith("_kb/history/") for p in dry.paths) and dry.bytes > 0
    assert SPACED not in dry.model_dump_json()
    assert holders(tmp_path, SPACED.encode()) == found  # a dry run removes nothing

    runner.calls.clear()
    job = svc.purge(SETUP, 2, "a citizen ID was uploaded", execute=True)
    assert job.kind == "purge" and job.status == "succeeded" and runner.calls == ["g1", "g5"]
    assert holders(tmp_path, SPACED.encode()) == []
    db = sqlite3.connect(svc.cfg.paths.cache / "llm.sqlite")
    assert [k for (k,) in db.execute("SELECT key FROM calls")] == ["keep"]
    db.close()
    db = sqlite3.connect(svc.cfg.paths.cache / CACHE_FILE)
    assert [k for (k,) in db.execute("SELECT key FROM vectors")] == ["unrelated"]
    db.close()

    v2 = next(r for r in load_version_records(svc.kb.versions) if r.doc_id.endswith(SETUP) and r.order == 2)
    assert v2.purged_at and v2.purge_reason == "a citizen ID was uploaded" and v2.purged_by_job == job.job_id
    assert v2.heading_path == [] and v2.sections_changed == [] and v2.order == 2 and v2.content_hash
    assert svc.state().kb_state in ("in_sync", "depends_pending")

    for jid in (leaked, fixed):
        with pytest.raises(UploadRejected, match="version 2 of .*setup.md was purged on .*a citizen ID"):
            svc.check_rollback(jid)
    with pytest.raises(UploadRejected, match="a purge cannot be undone"):
        svc.check_rollback(job.job_id)
    with pytest.raises(UploadRejected, match="already purged"):
        svc.purge(SETUP, 2, "again")

    later = queue_upload(svc, {SETUP: (NEW_SETUP + "\nMore.\n", "existing_knowledge_update")})
    svc.run(later)
    assert svc.check_rollback(later).job_id == later  # jobs after the replacing one still roll back


def test_a_purge_retried_after_a_cache_failure_still_empties_the_caches(upload_env, monkeypatch):  # type: ignore[no-untyped-def]
    """VACUUM can fail (disk full, database locked). The retry must still find and delete the cache rows, so the
    caches are cleared before the history file that their keys are computed from is removed."""
    svc, _ = upload_env
    _leak_then_fix(svc)
    _seed_caches(svc)
    real_connect = sqlite3.connect
    failed: list[bool] = []

    class FailVacuumOnce:
        def __init__(self, path):  # type: ignore[no-untyped-def]
            self._db = real_connect(path)

        def __getattr__(self, name):  # type: ignore[no-untyped-def]
            return getattr(self._db, name)

        def execute(self, sql, *args):  # type: ignore[no-untyped-def]
            if sql == "VACUUM" and not failed:
                failed.append(True)
                raise sqlite3.OperationalError("database or disk is full")
            return self._db.execute(sql, *args)

    monkeypatch.setattr("depgraph.upload.purge.sqlite3.connect", FailVacuumOnce)
    with pytest.raises(StageFailed) as e:
        svc.purge(SETUP, 2, "a citizen ID was uploaded", execute=True)
    job = e.value.job
    assert job.status == "failed" and job.retryable and failed
    monkeypatch.undo()

    assert svc.retry(job.job_id).status == "succeeded"
    db = sqlite3.connect(svc.cfg.paths.cache / "llm.sqlite")
    assert [k for (k,) in db.execute("SELECT key FROM calls")] == ["keep"]
    db.close()
    db = sqlite3.connect(svc.cfg.paths.cache / CACHE_FILE)
    assert [k for (k,) in db.execute("SELECT key FROM vectors")] == ["unrelated"]
    db.close()


def test_purge_removes_quotes_from_the_judgement_files_and_every_snapshot(upload_env, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Decision 128: G3 / G4 write quotes of the text, and later jobs copy those files into their snapshots."""
    svc, _ = upload_env
    prefix = svc.id_prefix
    row = {"pair_id": "p", "source": prefix + SETUP + "#install", "target": "x#y", "evidence_a": f"Card {SPACED}"}
    other = {"pair_id": "q", "source": "x#y", "target": "x#z", "evidence_a": "stays"}
    leaked = queue_upload(svc, {SETUP: (NEW_SETUP + "\nMore.\n", "existing_knowledge_update")})
    svc.run(leaked)
    path = svc.cfg.layout.depends_within_judgements
    path.write_text(json.dumps(row) + "\n" + json.dumps(other) + "\n", encoding="utf-8")
    between = svc.run(svc.create_depends().job_id).job_id
    svc.run(queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")}))
    later = queue_upload(svc, {"guide/scaling.md": (NEW_PAGE, "new_knowledge")})
    svc.run(later)
    found = holders(tmp_path, SPACED.encode())
    assert any(later in p for p in found) and any(between in p for p in found), found

    dry = svc.purge(SETUP, 2, "leak")
    assert isinstance(dry, PurgeReport) and dry.judgement_rows == 2  # the run folder and the later snapshot
    assert holders(tmp_path, SPACED.encode()) == found
    svc.purge(SETUP, 2, "leak", execute=True)
    assert holders(tmp_path, SPACED.encode()) == []
    assert [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] == [other]
    with pytest.raises(UploadRejected, match="was purged"):
        svc.check_rollback(between)


def test_a_rollback_after_a_purge_keeps_its_record(upload_env):  # type: ignore[no-untyped-def]
    """Decision 129: the job's backup of the versions file is older than the purge."""
    svc, runner = upload_env
    _leak_then_fix(svc)
    later = queue_upload(svc, {"guide/scaling.md": (NEW_PAGE, "new_knowledge")})
    svc.run(later)
    svc.purge(SETUP, 2, "leak", execute=True)

    def v2():  # type: ignore[no-untyped-def]
        return next(r for r in load_version_records(svc.kb.versions) if r.doc_id.endswith(SETUP) and r.order == 2)

    purged = v2()
    runner.calls.clear()
    runner.codes["g5"] = [2]  # the first try stops after the files are back: the second must still run g1
    with pytest.raises(StageFailed):
        svc.rollback(later)
    svc.rollback(later)
    assert v2() == purged and purged.purged_at
    assert runner.calls == ["g1", "g5", "g1", "g5"]
    assert not any(r.doc_id.endswith("scaling.md") for r in load_version_records(svc.kb.versions))
    rows = [json.loads(x) for x in svc.cfg.layout.versions.read_text(encoding="utf-8").splitlines()]
    assert next(r for r in rows if r["doc_id"].endswith(SETUP) and r["order"] == 2)["purged_at"] == purged.purged_at

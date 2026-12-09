"""The upload round end to end on mini-commonmark: g0 and g1 really run (in-process), g2 and g5 are scripted.

Covers the order of steps, exit codes 2 and 3, retry from the failed stage, rollback (docs/, versions, run folder,
state), the lock, a crash in the middle of the commit, and dropping DEPENDS edges of changed sections."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from depgraph.cli import main as depgraph_main
from depgraph.core.config import Config
from depgraph.core.errors import SetupError
from depgraph.shared.files import iter_jsonl, read_jsonl, sha256_file, write_jsonl
from depgraph.shared.schemas import edge_id
from depgraph_upload import jobs
from depgraph_upload.runner import StageRun
from depgraph_upload.service import StageFailed, UploadService
from depgraph_upload.store import UploadRejected, commit_files, docs_sha256

FIXTURES = Path(__file__).parent / "fixtures" / "datasets"
SETUP = "guide/setup.md"
NEW_SETUP = "---\ntitle: Setup\n---\n\nInstall the tools first.\n\n## Install\n\nRun the new installer.\n"
NEW_PAGE = "# Scaling\n\nRead [setup](setup.md) before scaling.\n"


@pytest.fixture(autouse=True)
def no_tokenizers(monkeypatch: pytest.MonkeyPatch) -> None:
    words: Callable[[str], int] = lambda text: len(text.split())  # noqa: E731
    monkeypatch.setattr("depgraph.shared.ingest.token_counter", lambda enc: words)
    monkeypatch.setattr("depgraph.shared.embedding.embedding_token_count", lambda emb, text: words(text))


class FakeRunner:
    """g0 / g1 run for real in this process; other stages return scripted exit codes (0 by default)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls: list[str] = []
        self.codes: dict[str, list[int]] = {}

    def fail(self, stage: str, *codes: int) -> None:
        self.codes[stage] = list(codes)

    def __call__(self, stage: str, args: list[str], log_path: Path, on_progress: Any) -> StageRun:
        self.calls.append(stage)
        scripted = self.codes.get(stage)
        if scripted:
            return StageRun(exit_code=scripted.pop(0), seconds=0.0, stderr_tail=f"STOP: {stage} scripted failure")
        if stage in ("g0", "g1"):
            out = io.StringIO()  # a subprocess's stdout is its own; keep this one off the test's stdout
            with contextlib.redirect_stdout(out):
                code = depgraph_main(["--config", str(self.cfg.config_file), stage, *args])
            return StageRun(exit_code=code, seconds=0.0, summary=json.loads(out.getvalue() or "{}"))
        on_progress(stage, 1, 1)
        return StageRun(exit_code=0, seconds=0.0, summary={"stage": stage})


@pytest.fixture
def env(make_config: Callable[..., Config], tmp_path: Path, capsys: pytest.CaptureFixture[str]):  # type: ignore[no-untyped-def]
    root = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-commonmark", root)
    cfg = make_config(
        dataset={"root": str(root), "versions": str(root / "_kb" / "versions.jsonl")},
        scope={"include": ["**"]},
        upload={"enabled": True},
    )
    args = ["--config", str(cfg.config_file)]
    assert depgraph_main([*args, "g0", "--no-env"]) == 0
    assert depgraph_main([*args, "g1"]) == 0
    runner = FakeRunner(cfg)
    svc = UploadService(cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True})
    svc.init()
    capsys.readouterr()
    return svc, runner


def upload(svc: UploadService, files: dict[str, tuple[str, str]]) -> str:
    """A planned and queued job: {dest_path: (text, upload_as)}."""
    job = svc.create()
    for dest, (text, kind) in files.items():
        f = svc.add_file(job.job_id, dest.rsplit("/", 1)[-1], text.encode())
        svc.update_file(job.job_id, f.file_id, upload_as=kind, dest_path=dest)  # type: ignore[arg-type]
    svc.plan(job.job_id)
    svc.commit(job.job_id)
    return job.job_id


def fingerprint(svc: UploadService) -> dict[str, Any]:
    manifest = json.loads((svc.cfg.corpus_dir / "manifest.json").read_text(encoding="utf-8"))
    return {
        "docs": docs_sha256(svc.kb.docs),
        "versions": sha256_file(svc.kb.versions),
        "corpus": manifest["fingerprint"],
        "nodes": sha256_file(svc.cfg.layout.nodes),
    }


TWO_FILES = {SETUP: (NEW_SETUP, "existing_knowledge_update"), "guide/scale.md": (NEW_PAGE, "new_knowledge")}


def test_upload_round_updates_docs_versions_and_graph_files(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    job_id = upload(svc, TWO_FILES)
    job = svc.run(job_id)
    assert runner.calls == ["g0", "g1", "g2", "g5"]
    assert job.status == "succeeded" and job.step is None and job.reached_g5
    assert (svc.kb.docs / "guide" / "scale.md").read_text(encoding="utf-8") == NEW_PAGE
    hist = job.commit["history_paths"][SETUP]  # type: ignore[index]
    assert (svc.kb.history / hist).read_bytes() == (FIXTURES / "mini-commonmark/docs" / SETUP).read_bytes()

    setup = [v for v in read_jsonl(svc.cfg.layout.versions) if v["doc_id"] == SETUP]
    assert [(v["order"], v["is_current"]) for v in sorted(setup, key=lambda v: v["order"])] == [(1, False), (2, True)]
    edges = read_jsonl(svc.cfg.layout.edges_version)
    assert [(e["source"], e["target"]) for e in edges if e["edge_type"] == "SUPERSEDES"] == [
        (SETUP + "@v0002", SETUP + "@v0001")
    ]
    changes = job.diff["changes"]  # type: ignore[index]
    assert changes["documents_added"] == ["guide/scale.md"] and changes["documents_changed"] == [SETUP]
    assert SETUP + "#configure" in changes["sections_removed"]
    assert job.diff["nodes"]["after"]["Version"] == 5  # type: ignore[index]  # 3 initial + 1 update + 1 new

    state = svc.state()
    assert state.kb_state == "depends_pending" and SETUP + "#install" in state.pending_sections
    assert SETUP + "#configure" not in state.pending_sections  # removed sections never wait
    assert not svc.kb.lock.exists() and not svc.kb.job(job_id).preview.exists()


def test_exit_2_fails_retryably_blocks_new_jobs_and_retry_resumes_at_the_stage(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    runner.fail("g2", 2)
    job_id = upload(svc, TWO_FILES)
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    job = e.value.job
    assert job.status == "failed" and job.step == "g2" and job.retryable and "code 2" in (job.error or "")
    assert svc.state().kb_state == "stale" and not svc.kb.lock.exists()
    with pytest.raises(UploadRejected) as busy:
        svc.create()
    assert busy.value.status == 409

    job = svc.retry(job_id)
    assert job.status == "succeeded" and runner.calls == ["g0", "g1", "g2", "g2", "g5"]
    assert [s.stage for s in job.stages] == ["g0", "g1", "g2", "g2", "g5"]


def test_exit_3_then_rollback_restores_everything(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    before, state_before = fingerprint(svc), svc.state()
    runner.fail("g5", 3)
    job_id = upload(svc, TWO_FILES)
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    assert not e.value.job.retryable and e.value.job.reached_g5
    assert fingerprint(svc) != before

    job = svc.rollback(job_id)
    assert job.status == "rolled_back" and runner.calls[-1] == "g5"  # Neo4j reloaded with the old graph
    assert fingerprint(svc) == before
    assert svc.state().kb_state == state_before.kb_state and not list(svc.kb.history.rglob("*.md"))
    svc.create()  # the knowledge base is free again


def test_rollback_of_a_succeeded_job_and_only_the_latest(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    before = fingerprint(svc)
    first = upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})
    svc.run(first)
    second = upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(second)
    with pytest.raises(UploadRejected, match="roll that back first"):
        svc.rollback(first)
    svc.rollback(second)
    svc.rollback(first)
    assert fingerprint(svc) == before and svc.state().pending_sections == []


def test_lock_held_by_another_live_job_refuses_to_run(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job_id = upload(svc, TWO_FILES)
    jobs.acquire_lock(svc.kb, "20990101T000000Z-9999")  # this process is alive
    with pytest.raises(UploadRejected) as e:
        svc.run(job_id)
    assert e.value.status == 409 and svc.job(job_id).status == "queued"
    jobs.release_lock(svc.kb, "20990101T000000Z-9999")
    assert svc.run(job_id).status == "succeeded"


def test_a_lock_of_a_dead_process_is_taken_over(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job_id = upload(svc, TWO_FILES)
    svc.kb.lock.write_text(json.dumps({"job_id": "x", "pid": 999_999_999, "created_at": "?"}), encoding="utf-8")
    assert svc.run(job_id).status == "succeeded"


def test_crash_during_commit_is_undone_on_restart_and_retried(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    before = fingerprint(svc)
    job_id = upload(svc, TWO_FILES)
    # what a process killed in the middle of the commit step leaves behind
    job = svc.job(job_id)
    jobs.transition(job, "running")
    job.step, job.snapshot_taken = "commit", True
    jp = svc.kb.job(job_id)
    from depgraph_upload.runner import snapshot_output
    from depgraph_upload.store import CommitItem, backup_file

    backup_file(jp.backup, "state.json", svc.kb.state)
    backup_file(jp.backup, "versions.jsonl", svc.kb.versions)
    snapshot_output(svc.cfg.out_dir, jp.snapshot)
    f = next(x for x in job.files if x.filename == "scale.md")
    commit_files(svc.kb, jp.backup, [CommitItem(dest_path="guide/scale.md", source=jp.incoming_file(f.file_id),
                                                sha256=f.sha256)], "2026-12-09T00:00:00+00:00")  # fmt: skip
    jobs.save_job(svc.kb, job)
    svc.kb.lock.write_text(json.dumps({"job_id": job_id, "pid": 999_999_999, "created_at": "?"}), encoding="utf-8")
    assert docs_sha256(svc.kb.docs) != before["docs"]

    svc2 = UploadService(svc.cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True})
    assert svc2.recovered == [job_id]
    assert docs_sha256(svc.kb.docs) == before["docs"] and sha256_file(svc.kb.versions) == before["versions"]
    job = svc2.job(job_id)
    assert job.status == "failed" and job.step == "commit" and svc2.state().kb_state == "stale"
    assert svc2.retry(job_id).status == "succeeded"
    assert (svc.kb.docs / "guide" / "scale.md").exists()


def _depends(s: str, t: str) -> dict[str, Any]:
    return {"edge_id": edge_id("DEPENDS", s, t), "edge_type": "DEPENDS", "source": s, "target": t,
            "cross_document": s.split("#")[0] != t.split("#")[0], "directed": True, "method": "test",
            "run_id": "test-run", "attrs": {"evidence_source": "a", "evidence_target": "b"}}  # fmt: skip


def test_depends_edges_of_changed_or_removed_sections_are_dropped(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    lay = svc.cfg.layout
    keep = _depends("guide/deploy.md#deploy", "README.md#handbook")
    write_jsonl(lay.edges_depends_within, [_depends(SETUP + "#configure", SETUP + "#_intro")], None, "edge_id")
    write_jsonl(lay.edges_depends_cross, [keep, _depends("guide/deploy.md#deploy", SETUP + "#install")], None,
                "edge_id")  # fmt: skip
    job = svc.run(upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")}))
    assert read_jsonl(lay.edges_depends_within) == []
    assert [e["edge_id"] for e in iter_jsonl(lay.edges_depends_cross)] == [keep["edge_id"]]
    assert job.diff["depends_dropped"] == {"edges_depends_within.jsonl": 1, "edges_depends_cross.jsonl": 1}  # type: ignore[index]


def test_draft_rules_limits_and_cancel(env, make_config):  # type: ignore[no-untyped-def]
    svc, _ = env
    job = svc.create()
    f = svc.add_file(job.job_id, "x.md", b"# X\n")
    with pytest.raises(UploadRejected, match="set upload_as and dest_path"):
        svc.plan(job.job_id)
    with pytest.raises(UploadRejected, match="plan it first"):
        svc.commit(job.job_id)
    svc.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path="x.md")
    svc.plan(job.job_id)
    svc.update_file(job.job_id, f.file_id, note="changed after the plan")
    assert svc.job(job.job_id).status == "draft"  # a change needs a new plan
    assert svc.cancel(job.job_id).status == "cancelled"
    with pytest.raises(UploadRejected, match="cannot be cancelled"):
        svc.cancel(job.job_id)

    small = make_config(**{**_cfg_overrides(svc), "upload": {"enabled": True, "max_files": 1, "max_file_mb": 0.0001}})
    svc2 = UploadService(small, run_stage=FakeRunner(small))
    j = svc2.create()
    svc2.add_file(j.job_id, "a.md", b"# A\n")
    with pytest.raises(UploadRejected) as e:
        svc2.add_file(j.job_id, "b.md", b"# B\n")
    assert e.value.status == 413
    with pytest.raises(UploadRejected) as e:
        svc2.add_file(j.job_id, "a.md", b"# A\n" * 100, file_id="f001")
    assert e.value.status == 413


def _cfg_overrides(svc: UploadService) -> dict[str, Any]:
    return {
        "dataset": {"root": str(svc.cfg.dataset.root), "versions": str(svc.cfg.dataset.versions)},
        "scope": {"include": ["**"]},
    }


def test_neo4j_down_refuses_commit_with_503(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    down = UploadService(svc.cfg, run_stage=runner, neo4j_check=lambda c: {"ok": False, "error": "ServiceUnavailable"})
    job = down.create()
    f = down.add_file(job.job_id, "x.md", b"# X\n")
    down.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path="x.md")
    down.plan(job.job_id)
    with pytest.raises(UploadRejected) as e:
        down.commit(job.job_id)
    assert e.value.status == 503 and down.job(job.job_id).status == "planned"


def test_upload_off_in_config_is_refused(make_config):  # type: ignore[no-untyped-def]
    with pytest.raises(SetupError, match="upload is off"):
        UploadService(make_config())


def test_cli_end_to_end(env, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch):  # type: ignore[no-untyped-def]
    svc, runner = env
    from depgraph_upload import cli

    real = cli.UploadService
    monkeypatch.setattr(
        cli, "UploadService", lambda cfg: real(cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True})
    )
    page = tmp_path / "scale.md"
    page.write_text(NEW_PAGE, encoding="utf-8")
    args = ["--config", str(svc.cfg.config_file)]
    assert cli.main([*args, "add", str(page), "--as", "new_knowledge", "--dir", "guide"]) == 0
    job_id = json.loads(capsys.readouterr().out)["job_id"]
    assert cli.main([*args, "plan", job_id]) == 0
    assert json.loads(capsys.readouterr().out)["plan"]["documents_new"] == ["guide/scale.md"]
    assert cli.main([*args, "commit", job_id]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "succeeded"
    assert cli.main([*args, "state"]) == 0
    assert json.loads(capsys.readouterr().out)["kb_state"] == "depends_pending"
    assert cli.main([*args, "rollback", job_id]) == 0
    capsys.readouterr()
    assert cli.main([*args, "status", "nope"]) == 2
    assert "not a job id" in capsys.readouterr().err
    runner.fail("g1", 3)
    assert cli.main([*args, "add", str(page), "--as", "new_knowledge", "--dir", "guide"]) == 0
    job_id = json.loads(capsys.readouterr().out)["job_id"]
    cli.main([*args, "plan", job_id])
    assert cli.main([*args, "commit", job_id]) == 3
    assert "depgraph-upload retry" in capsys.readouterr().err

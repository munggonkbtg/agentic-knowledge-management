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

from conftest import fake_tokenizer, leave_record
from depgraph.cli import main as depgraph_main
from depgraph.core.config import Config
from depgraph.core.errors import SetupError
from depgraph.shared.files import iter_jsonl, read_jsonl, sha256_file, write_jsonl
from depgraph.shared.schemas import edge_id
from depgraph.shared.versions import load_version_records
from depgraph_upload import jobs
from depgraph_upload.api import service_from_config
from depgraph_upload.runner import StageRun
from depgraph_upload.service import NeedsDecision, StageFailed, UploadService
from depgraph_upload.store import UploadRejected, commit_files, docs_sha256
from depgraph_upload.versions import write_records

FIXTURES = Path(__file__).parent / "fixtures" / "datasets"
SETUP = "guide/setup.md"
NEW_SETUP = "---\ntitle: Setup\n---\n\nInstall the tools first.\n\n## Install\n\nRun the new installer.\n"
NEW_PAGE = "# Scaling\n\nRead [setup](setup.md) before scaling.\n"


@pytest.fixture(autouse=True)
def no_tokenizers(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tokenizer(monkeypatch)


class FakeRunner:
    """g0 / g1 run for real in this process; other stages return scripted exit codes (0 by default)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls: list[str] = []
        self.codes: dict[str, list[int]] = {}
        self.effects: dict[str, Callable[[], None]] = {}  # what a stage writes before it exits

    def fail(self, stage: str, *codes: int) -> None:
        self.codes[stage] = list(codes)

    def __call__(self, stage: str, args: list[str], log_path: Path, on_progress: Any) -> StageRun:
        self.calls.append(stage)
        if stage in self.effects:
            self.effects[stage]()
        scripted = self.codes.get(stage)
        if stage in ("g2", "g3", "g4") and (not scripted or scripted[0] == 4):
            leave_record(self.cfg, stage)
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
    svc = UploadService(cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True}, llm_check=lambda c: {"ok": True})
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
    svc.commit(job.job_id, "test")  # NEW_SETUP drops most of the page: the plan asks (decision 120)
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


def test_a_cleanup_error_does_not_fail_a_succeeded_job(env, monkeypatch):  # type: ignore[no-untyped-def]
    """Before, an error in the housekeeping after `succeeded` was saved turned the job failed and the KB stale."""
    svc, _ = env

    def broken(job: Any) -> None:
        raise OSError("unreadable job.json")

    monkeypatch.setattr(svc, "_cleanup", broken)
    job = svc.run(upload(svc, TWO_FILES))
    assert job.status == "succeeded" and svc.job(job.job_id).status == "succeeded"
    assert svc.state().kb_state in ("in_sync", "depends_pending")


def test_one_unreadable_job_turns_uploads_off_instead_of_stopping_the_viewer(env):  # type: ignore[no-untyped-def]
    """A job.json from a newer schema (or edited by hand) fails validation. Before, that ValueError escaped
    service_from_config and the viewer did not start."""
    svc, _ = env
    job = svc.create()
    path = svc.kb.job(job.job_id).job_file
    path.write_text(path.read_text(encoding="utf-8").replace("{", '{"from_the_future": 1, ', 1), encoding="utf-8")
    assert service_from_config(svc.cfg.config_file) is None


def test_an_edit_made_while_cleanup_runs_is_kept(env, monkeypatch):  # type: ignore[no-untyped-def]
    """Cleanup resets older planned jobs to draft. Before, it wrote back the copy it read before taking any lock, so
    an edit another tab saved in between was lost (the tab had been told 200)."""
    svc, _ = env
    other = svc.create()
    f = svc.add_file(other.job_id, "scale.md", NEW_PAGE.encode())
    svc.update_file(other.job_id, f.file_id, upload_as="new_knowledge", dest_path="guide/scale.md")
    svc.plan(other.job_id)
    job_id = upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    real_jobs = svc.jobs

    def jobs_then_edit(limit: int | None = None) -> list[Any]:
        listed = real_jobs(limit)
        if svc.job(other.job_id).status == "planned":  # the other tab saves right after cleanup listed the jobs
            svc.update_file(other.job_id, f.file_id, dest_path="guide/moved.md")
        return listed

    monkeypatch.setattr(svc, "jobs", jobs_then_edit)
    assert svc.run(job_id).status == "succeeded"
    kept = svc.job(other.job_id)
    assert kept.status == "draft" and kept.file(f.file_id).dest_path == "guide/moved.md"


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


def test_docs_changed_after_queueing_fails_not_retryably(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job_id = upload(svc, TWO_FILES)
    (svc.kb.docs / "guide" / "hand-edit.md").write_text("# Edited by hand\n", encoding="utf-8")
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    job = e.value.job
    assert job.status == "failed" and job.step == "commit" and not job.retryable
    assert "docs/ changed since the plan" in (job.error or "")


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
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    job = e.value.job
    assert isinstance(e.value.__cause__, UploadRejected) and e.value.__cause__.status == 409
    assert job.status == "failed" and job.retryable and "not started" in (job.error or "")  # not left queued
    assert svc.state().kb_state == "in_sync" and jobs.read_lock(svc.kb).job_id == "20990101T000000Z-9999"  # type: ignore[union-attr]
    jobs.release_lock(svc.kb, "20990101T000000Z-9999")
    assert svc.retry(job_id).status == "succeeded"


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


def test_add_file_suggests_the_document_it_probably_updates_and_sets_nothing(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job = svc.create()
    f = svc.add_file(job.job_id, "setpu.md", b"---\ntitle: Setup\n---\n## Install\n")  # a typo of guide/setup.md
    assert [(m.path, m.level, m.reasons) for m in f.matches] == [("guide/setup.md", "likely", ["same_title"])]
    assert (f.upload_as, f.dest_path) == (None, None)  # decision 78: the uploader chooses
    assert svc.job(job.job_id).files[0].matches == f.matches  # kept in job.json
    svc.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path="other.md", base_version=3)
    g = svc.add_file(job.job_id, "other.md", b"# Something else\n", file_id=f.file_id)  # new bytes, same file
    assert (g.matches, g.upload_as, g.dest_path, g.base_version) == ([], "new_knowledge", "other.md", 3)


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


def test_a_file_with_secrets_or_personal_data_is_refused_at_commit(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job = svc.create()
    f = svc.add_file(job.job_id, "x.md", b"# X\n\nkey AKIAABCDEFGHIJKLMNOP\n")
    svc.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path="x.md")
    svc.plan(job.job_id)
    with pytest.raises(UploadRejected, match="aws_access_key") as e:
        svc.commit(job.job_id)
    assert e.value.status == 422 and svc.job(job.job_id).status == "cancelled"  # QA-020: copies removed


def test_files_added_at_once_from_several_threads_are_all_kept(env):  # type: ignore[no-untyped-def]
    from concurrent.futures import ThreadPoolExecutor

    svc, _ = env
    job = svc.create()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: svc.add_file(job.job_id, f"p{i}.md", f"# P{i}\n".encode(), file_id=f"f{i}"), range(8)))
    assert sorted(f.file_id for f in svc.job(job.job_id).files) == sorted(f"f{i}" for i in range(8))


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


# ---------------------------------------------------------------- DEPENDS round (phase 4)


def _g3_writes(svc: UploadService, edges: list[dict[str, Any]], new_calls: int) -> Callable[[], None]:
    def write() -> None:
        lay = svc.cfg.layout
        write_jsonl(lay.edges_depends_within, edges, None, "edge_id")
        stats = {"calls": 10, "cache_hits": 10 - new_calls, "new_calls": new_calls, "seconds_per_call_mean": 1.5}
        lay.stats("g3_depends_within").parent.mkdir(parents=True, exist_ok=True)
        lay.stats("g3_depends_within").write_text(json.dumps(stats), encoding="utf-8")

    return write


def _g4_writes(svc: UploadService, edges: list[dict[str, Any]], per_section: float) -> Callable[[], None]:
    def write() -> None:
        lay = svc.cfg.layout
        write_jsonl(lay.edges_depends_cross, edges, None, "edge_id")
        stats = {
            "sections": 8,
            "edges": len(edges),
            "edges_per_section": per_section,
            "def_use": {"calls": 8, "cache_hits": 6, "new_calls": 2},
            "counterfactual": {"calls": 4, "cache_hits": 4, "new_calls": 0},
            "post_g4_checkpoint": {"value": per_section, "passed": per_section >= 0.1},
        }
        lay.stats("g4_depends_cross").write_text(json.dumps(stats), encoding="utf-8")

    return write


WITHIN = _depends(SETUP + "#install", SETUP + "#_intro")
CROSS = _depends("guide/deploy.md#deploy", SETUP + "#install")


def test_depends_round_clears_pending_sections(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    svc.run(upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")}))
    assert svc.state().kb_state == "depends_pending"
    pending = len(svc.state().pending_sections)
    runner.calls.clear()
    runner.effects = {"g3": _g3_writes(svc, [WITHIN], new_calls=2), "g4": _g4_writes(svc, [CROSS], 0.5)}

    job = svc.run(svc.create_depends().job_id)
    assert runner.calls == ["g3", "g4", "g5"] and job.status == "succeeded" and job.kind == "depends"
    assert job.diff["depends_after"] == {"DEPENDS": 2}  # type: ignore[index]
    assert job.diff["pending_sections_judged"] == pending  # type: ignore[index]
    assert job.diff["llm"]["total"] == {"calls": 22, "cache_hits": 18, "new_calls": 4}  # type: ignore[index]
    assert svc.state().kb_state == "in_sync" and svc.state().pending_sections == []


def test_depends_round_refused_without_llm_server(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    down = UploadService(
        svc.cfg,
        run_stage=runner,
        neo4j_check=lambda c: {"ok": True},
        llm_check=lambda c: {"ok": False, "error": "cannot reach the LLM"},
    )
    with pytest.raises(UploadRejected) as e:
        down.create_depends()
    assert e.value.status == 503 and "cannot reach the LLM" in str(e.value) and down.jobs() == []


def test_g4_checkpoint_stops_in_needs_decision_then_load(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    runner.effects = {"g3": _g3_writes(svc, [], new_calls=0), "g4": _g4_writes(svc, [CROSS], 0.05)}
    runner.fail("g4", 4)
    job_id = svc.create_depends().job_id
    with pytest.raises(NeedsDecision) as e:
        svc.run(job_id)
    job = e.value.job
    assert job.status == "needs_decision" and job.step == "g5" and "g5" not in runner.calls
    assert job.decision["edges_per_section"] == 0.05 and job.decision["threshold"] == 0.1  # type: ignore[index]
    assert not svc.kb.lock.exists() and svc.state().kb_state == "stale"
    with pytest.raises(UploadRejected):
        svc.create()  # nothing else runs while the decision waits
    with pytest.raises(UploadRejected, match="load or rollback"):
        svc.decide(job_id, "maybe")

    job = svc.decide(job_id, "load")
    assert job.status == "succeeded" and runner.calls[-1] == "g5"
    assert job.decision["choice"] == "load"  # type: ignore[index]
    assert [e["edge_id"] for e in iter_jsonl(svc.cfg.layout.edges_depends_cross)] == [CROSS["edge_id"]]
    assert svc.state().kb_state == "in_sync"


def test_g4_checkpoint_then_rollback_restores_the_depends_files(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    lay = svc.cfg.layout
    write_jsonl(lay.edges_depends_within, [WITHIN], None, "edge_id")  # an earlier round's edges; no cross file
    state_before = svc.state()
    runner.effects = {"g3": _g3_writes(svc, [], new_calls=1), "g4": _g4_writes(svc, [CROSS], 0.05)}
    runner.fail("g4", 4)
    job_id = svc.create_depends().job_id
    with pytest.raises(NeedsDecision):
        svc.run(job_id)
    job = svc.decide(job_id, "rollback")
    assert job.status == "rolled_back" and "g5" not in runner.calls  # G5 never ran: Neo4j still has the old graph
    assert [e["edge_id"] for e in iter_jsonl(lay.edges_depends_within)] == [WITHIN["edge_id"]]
    assert not lay.edges_depends_cross.exists() and not lay.stats("g4_depends_cross").exists()
    assert svc.state().kb_state == state_before.kb_state


def test_an_upload_cannot_be_rolled_back_under_a_later_depends_round(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    first = upload(svc, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})
    svc.run(first)
    runner.effects = {"g3": _g3_writes(svc, [], 0), "g4": _g4_writes(svc, [], 0.5)}
    dep = svc.run(svc.create_depends().job_id)
    with pytest.raises(UploadRejected, match="roll that back first"):
        svc.rollback(first)
    svc.rollback(dep.job_id)
    assert svc.rollback(first).status == "rolled_back"


def test_cli_depends_and_decide(env, capsys: pytest.CaptureFixture[str], monkeypatch):  # type: ignore[no-untyped-def]
    svc, runner = env
    from depgraph_upload import cli

    real = cli.UploadService

    def make(cfg: Config) -> UploadService:
        return real(cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True}, llm_check=lambda c: {"ok": True})

    monkeypatch.setattr(cli, "UploadService", make)
    runner.effects = {"g3": _g3_writes(svc, [], 0), "g4": _g4_writes(svc, [], 0.0)}
    runner.fail("g4", 4)
    args = ["--config", str(svc.cfg.config_file)]
    assert cli.main([*args, "depends"]) == 4
    out, err = capsys.readouterr()
    job_id = json.loads(out)["job_id"]
    assert f"decide {job_id} load" in err
    assert cli.main([*args, "decide", job_id, "load"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "succeeded"


def test_a_failed_depends_round_keeps_pending_sections(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    svc.run(upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")}))
    pending = svc.state().pending_sections
    runner.fail("g3", 2)
    job_id = svc.create_depends().job_id
    with pytest.raises(StageFailed):
        svc.run(job_id)
    assert svc.state().kb_state == "stale" and svc.state().pending_sections == pending
    svc.rollback(job_id)
    assert svc.state().kb_state == "depends_pending" and svc.state().pending_sections == pending


def test_update_of_a_document_without_a_version_is_refused_at_plan(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    write_records(svc.kb.versions, [r for r in load_version_records(svc.kb.versions) if r.doc_id != "README.md"])
    job = svc.create()
    f = svc.add_file(job.job_id, "README.md", b"# Read me\n\nNew text.\n")
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path="README.md")
    with pytest.raises(UploadRejected, match="have no version") as e:
        svc.plan(job.job_id)
    assert e.value.status == 409 and svc.job(job.job_id).status == "draft"


def test_rollback_is_refused_once_the_snapshot_is_pruned(env):  # type: ignore[no-untyped-def]
    svc, _ = env
    job_id = upload(svc, TWO_FILES)
    svc.run(job_id)
    before = fingerprint(svc)
    shutil.rmtree(svc.kb.job(job_id).backup)  # what _cleanup does beyond upload.keep_snapshots
    with pytest.raises(UploadRejected, match="was removed") as e:
        svc.rollback(job_id)
    assert e.value.status == 409 and fingerprint(svc) == before and svc.job(job_id).status == "succeeded"


def test_a_rollback_that_stops_half_way_is_marked_failed_and_only_rolled_back_again(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    before = fingerprint(svc)
    job_id = upload(svc, TWO_FILES)
    svc.run(job_id)
    runner.fail("g5", 2)  # the reload of the old graph fails once
    with pytest.raises(StageFailed):
        svc.rollback(job_id)
    job = svc.job(job_id)
    assert job.status == "failed" and job.step == "rollback" and "roll back again" in (job.error or "")
    assert svc.state().kb_state == "stale" and not svc.kb.lock.exists()
    with pytest.raises(UploadRejected, match="roll it back again"):
        svc.retry(job_id)
    with pytest.raises(UploadRejected, match="roll it back again"):
        svc.run(job_id)
    assert svc.rollback(job_id).status == "rolled_back" and fingerprint(svc) == before


def test_wrong_g1_files_stop_the_job_and_a_retry_rebuilds_them(env):  # type: ignore[no-untyped-def]
    """QA CR-08: g1 says exit 0 but its file lost rows; the retry must not skip g1 as up to date."""
    svc, runner = env
    job_id, real, nodes = upload(svc, TWO_FILES), svc._run_stage, svc.cfg.layout.nodes

    def cut(stage, *args):  # type: ignore[no-untyped-def]
        r = real(stage, *args)
        if stage == "g1":
            nodes.write_text("".join(nodes.read_text().splitlines(keepends=True)[:2]))
        return r

    svc._run_stage = cut
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    assert "nodes.jsonl" in (e.value.job.error or "") and e.value.job.retryable
    assert "g5" not in runner.calls and svc.state().kb_state == "stale"
    svc._run_stage = real
    assert svc.retry(job_id).status == "succeeded" and len(nodes.read_text().splitlines()) > 2


def _cut(path: Path) -> None:
    rows = path.read_text().splitlines(keepends=True)
    path.write_text("".join(rows[: len(rows) // 2]))


@pytest.mark.parametrize("stage", ["g2", "g3", "g4"])
@pytest.mark.parametrize("fault", ["writes nothing", "file cut", "nodes changed"])
def test_g2_to_g4_with_wrong_files_stop_before_neo4j(env, stage: str, fault: str):  # type: ignore[no-untyped-def]
    """Decision 125: the stage says exit 0, its files are wrong. A cut DEPENDS file would lose edges and clear the
    sections that wait for the round."""
    svc, runner = env
    lay = svc.cfg.layout
    runner.effects = {
        "g2": lambda: write_jsonl(lay.edges_related, [WITHIN, CROSS], None, "edge_id"),
        "g3": _g3_writes(svc, [WITHIN, CROSS], 0),
        "g4": _g4_writes(svc, [WITHIN, CROSS], 0.5),
    }
    if stage != "g2":
        svc.run(upload(svc, TWO_FILES))
        svc.run(svc.create_depends().job_id)  # an earlier good round: its stats must not pass for this one's
        svc.run(upload(svc, {"guide/more.md": ("# More\n\nText.\n", "new_knowledge")}))
    job_id = upload(svc, TWO_FILES) if stage == "g2" else svc.create_depends().job_id
    pending, real = svc.state().pending_sections, svc._run_stage
    written = {"g2": lay.edges_related, "g3": lay.edges_depends_within, "g4": lay.edges_depends_cross}[stage]

    def broken(s, *args):  # type: ignore[no-untyped-def]
        if s == stage and fault == "writes nothing":
            return StageRun(exit_code=0, seconds=0.0)
        r = real(s, *args)
        if s == stage:
            _cut(written if fault == "file cut" else lay.nodes)
        return r

    runner.calls.clear()
    svc._run_stage = broken
    with pytest.raises(StageFailed) as e:
        svc.run(job_id)
    job = e.value.job
    assert job.status == "failed" and job.retryable and job.step == stage and "not what the stages wrote" in job.error
    assert "g5" not in runner.calls and svc.state().kb_state == "stale"
    assert set(pending) <= set(svc.state().pending_sections)  # nothing was marked as judged
    svc._run_stage = real
    if fault != "nodes changed":  # the stage's own files come back with a retry
        assert svc.retry(job_id).status == "succeeded"
    else:  # a retry would read the cut nodes.jsonl and record it as right
        with pytest.raises(StageFailed):
            svc.retry(job_id)
        assert "g5" not in runner.calls
        assert svc.rollback(job_id).status == "rolled_back"


def test_a_g4_that_asks_for_a_decision_is_checked_first(env):  # type: ignore[no-untyped-def]
    svc, runner = env
    svc.run(upload(svc, TWO_FILES))
    runner.effects = {"g3": _g3_writes(svc, [], 0), "g4": _g4_writes(svc, [CROSS, WITHIN], 0.05)}
    runner.fail("g4", 4)
    real = svc._run_stage

    def broken(s, *args):  # type: ignore[no-untyped-def]
        r = real(s, *args)
        if s == "g4":
            _cut(svc.cfg.layout.edges_depends_cross)
        return r

    svc._run_stage = broken
    with pytest.raises(StageFailed) as e:
        svc.run(svc.create_depends().job_id)
    assert e.value.job.status == "failed" and "edges_depends_cross.jsonl" in (e.value.job.error or "")

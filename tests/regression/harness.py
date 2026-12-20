"""Shared helpers for the QA upload tests: a dataset copy in tmp_path, g0/g1 run in-process, other stages scripted,
and a byte-level picture of everything a job may change."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import leave_record
from depgraph.core.config import Config
from depgraph.pipeline.cli import main as depgraph_main
from depgraph.upload.runner import StageRun
from depgraph.upload.service import UploadService

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "datasets"
SETUP = "guide/setup.md"
NEW_SETUP = "---\ntitle: Setup\n---\n\nInstall the tools first.\n\n## Install\n\nRun the new installer.\n"
NEW_PAGE = "# Scaling\n\nRead [setup](setup.md) before scaling.\n"


class Runner:
    """g0 / g1 run for real in this process; other stages exit 0 unless scripted. `before[stage]` runs first and may
    raise (fault injection)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls: list[str] = []
        self.codes: dict[str, list[int]] = {}
        self.before: dict[str, Callable[[], None]] = {}

    def fail(self, stage: str, *codes: int) -> None:
        self.codes[stage] = list(codes)

    def __call__(self, stage: str, args: list[str], log_path: Path, on_progress: Any) -> StageRun:
        self.calls.append(stage)
        if stage in self.before:
            self.before[stage]()
        scripted = self.codes.get(stage)
        if stage in ("g2", "g3", "g4") and (not scripted or scripted[0] == 4):
            leave_record(self.cfg, stage)
        if scripted:
            return StageRun(exit_code=scripted.pop(0), seconds=0.0, stderr_tail=f"STOP: {stage} scripted")
        if stage in ("g0", "g1"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = depgraph_main(["--config", str(self.cfg.config_file), stage, *args])
            return StageRun(exit_code=code, seconds=0.0, summary=json.loads(out.getvalue() or "{}"))
        on_progress(stage, 1, 1)
        return StageRun(exit_code=0, seconds=0.0, summary={"stage": stage})


def make_service(cfg: Config, runner: Runner) -> UploadService:
    return UploadService(cfg, run_stage=runner, neo4j_check=lambda c: {"ok": True}, llm_check=lambda c: {"ok": True})


@pytest.fixture
def upload_env(make_config: Callable[..., Config], tmp_path: Path):  # type: ignore[no-untyped-def]
    """(service, runner) on a copy of mini-commonmark after g0, g1 and `init`."""
    root = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-commonmark", root)
    cfg = make_config(
        dataset={"root": str(root), "versions": str(root / "_kb" / "versions.jsonl")},
        scope={"include": ["**"]},
        upload={"enabled": True},
    )
    runner = Runner(cfg)
    assert runner("g0", ["--no-env"], tmp_path / "x.log", None).exit_code == 0
    assert runner("g1", [], tmp_path / "x.log", None).exit_code == 0
    runner.calls.clear()
    svc = make_service(cfg, runner)
    svc.init()
    return svc, runner


def queue_upload(svc: UploadService, files: dict[str, tuple[str, str]]) -> str:
    """A planned and queued job: {dest_path: (text, upload_as)}."""
    job = svc.create()
    for dest, (text, kind) in files.items():
        f = svc.add_file(job.job_id, dest.rsplit("/", 1)[-1], text.encode())
        svc.update_file(job.job_id, f.file_id, upload_as=kind, dest_path=dest)  # type: ignore[arg-type]
    svc.plan(job.job_id)
    svc.commit(job.job_id, "test")  # NEW_SETUP drops most of the page: the plan asks (decision 120)
    return job.job_id


def tree_hashes(root: Path, skip: tuple[str, ...] = ()) -> dict[str, str]:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(rel.startswith(s) for s in skip):
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def kb_picture(svc: UploadService) -> dict[str, Any]:
    """Every file a job may change, byte by byte: docs/, _kb/ (minus jobs/, the lock files and the job counter, which
    only counts up, decision 109) and the run folder
    (minus stats, whose timestamps change on every stage)."""
    return {
        "docs": tree_hashes(svc.kb.docs),
        "kb": tree_hashes(svc.kb.kb, skip=("jobs/", "LOCK", "state.json", "job_seq")),
        # state.json: what it means, not its bytes (a missing file reads as in_sync; last_job / time always change)
        "state": svc.state().model_dump(include={"kb_state", "pending_sections"}),
        "run": tree_hashes(svc.cfg.out_dir, skip=("stats/",)),
    }

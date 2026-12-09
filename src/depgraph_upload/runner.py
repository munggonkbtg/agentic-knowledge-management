"""Run `depgraph` stages as subprocesses, read their progress, and snapshot / restore the run folder
(docs/upload_plan.md 4.5).

Each stage is `python -m depgraph.cli --config <config> <stage> [args]` in its own process: the JSON summary on
stdout is kept, stderr goes to `logs/<stage>.log` and its `[tag] k/n calls` lines (`shared/common.progress`) are
read as progress. Tests pass their own `RunStage` instead of the subprocess one.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

PROGRESS_RE = re.compile(r"^\[(?P<tag>[\w-]+)\] (?P<done>\d+)/(?P<total>\d+) calls\b")
JOB_ENV = "DEPGRAPH_UPLOAD_JOB"  # set for the stage processes, so the `depgraph` CLI knows the lock is ours
TAIL_LINES = 20

# what an exit code means for the job (README "Exit codes", decision 60)
OUTCOME = {0: "ok", 2: "retry", 3: "check", 4: "decision"}


@dataclass
class StageRun:
    exit_code: int
    seconds: float
    summary: dict[str, Any] = field(default_factory=dict)
    stderr_tail: str = ""


OnProgress = Callable[[str, int, int], None]


class RunStage(Protocol):
    def __call__(self, stage: str, args: list[str], log_path: Path, on_progress: OnProgress) -> StageRun: ...


def parse_progress(line: str) -> tuple[str, int, int] | None:
    m = PROGRESS_RE.match(line.strip())
    return (m["tag"], int(m["done"]), int(m["total"])) if m else None


def outcome(exit_code: int) -> str:
    return OUTCOME.get(exit_code, "check")


def subprocess_runner(config_file: Path, job_id: str) -> RunStage:
    """The real runner: one `depgraph` process per stage, from the repository root of the config."""
    cwd = config_file.resolve().parent.parent

    def run(stage: str, args: list[str], log_path: Path, on_progress: OnProgress) -> StageRun:
        cmd = [sys.executable, "-m", "depgraph.cli", "--config", str(config_file), stage, *args]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", JOB_ENV: job_id}
        log_path.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        tail: list[str] = []
        out_path = log_path.with_suffix(".json")  # stdout to a file: a pipe could fill while stderr is read
        with (
            log_path.open("w", encoding="utf-8") as log,
            out_path.open("w", encoding="utf-8") as out,
            subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdout=out,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            ) as proc,
        ):
            assert proc.stderr is not None
            for line in proc.stderr:
                log.write(line)
                log.flush()
                tail = [*tail[-(TAIL_LINES - 1) :], line.rstrip()]
                p = parse_progress(line)
                if p:
                    on_progress(*p)
            code = proc.wait()
        return StageRun(
            exit_code=code,
            seconds=round(time.perf_counter() - t0, 1),
            summary=_summary(out_path.read_text(encoding="utf-8")),
            stderr_tail="\n".join(tail),
        )

    return run


def _summary(stdout: str) -> dict[str, Any]:
    try:
        data = json.loads(stdout)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def brief(summary: dict[str, Any]) -> dict[str, Any]:
    """The few values of a stage summary worth keeping in job.json (counts and checks, not the whole report)."""
    keep = ("stage", "nodes", "edges", "checks", "counts", "fingerprint", "skipped", "version", "llm_calls")
    return {k: summary[k] for k in keep if k in summary}


# ---------------------------------------------------------------- snapshot of output/<run_id>/


def snapshot_output(out_dir: Path, snapshot: Path) -> None:
    """Copy the run folder to the job's snapshot/ (an empty marker when the run has no folder yet)."""
    if snapshot.exists():
        shutil.rmtree(snapshot)
    if out_dir.is_dir():
        shutil.copytree(out_dir, snapshot / "run")
    else:
        snapshot.mkdir(parents=True)
    (snapshot / "taken.json").write_text(json.dumps({"existed": out_dir.is_dir()}), encoding="utf-8")


def restore_output(snapshot: Path, out_dir: Path) -> None:
    """Put the run folder back as it was in the snapshot (removed if it did not exist)."""
    marker = snapshot / "taken.json"
    if not marker.exists():
        raise FileNotFoundError(f"no snapshot in {snapshot}")
    existed = json.loads(marker.read_text(encoding="utf-8"))["existed"]
    if out_dir.exists():
        shutil.rmtree(out_dir)
    if existed:
        shutil.copytree(snapshot / "run", out_dir)


def snapshot_files(files: list[Path], root: Path, snapshot: Path) -> None:
    """Copy some files of the run folder (those G3 / G4 write) to snapshot/, recording which existed."""
    if snapshot.exists():
        shutil.rmtree(snapshot)
    snapshot.mkdir(parents=True)
    existed = {}
    for f in files:
        rel = f.relative_to(root).as_posix()
        existed[rel] = f.exists()
        if f.exists():
            target = snapshot / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
    (snapshot / "files.json").write_text(json.dumps(existed, sort_keys=True), encoding="utf-8")


def restore_files_snapshot(snapshot: Path, root: Path) -> None:
    existed: dict[str, bool] = json.loads((snapshot / "files.json").read_text(encoding="utf-8"))
    for rel, was in existed.items():
        target = root / rel
        if was:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snapshot / "files" / rel, target)
        else:
            target.unlink(missing_ok=True)

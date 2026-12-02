"""runs/<run_id>/config.json: effective config, code commit and dataset folder (+ its git commit, if any)."""

from __future__ import annotations

import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from depgraph.config import Config
from depgraph.infra.jsonl import write_json


def _git(repo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def git_info(repo: Path) -> dict[str, Any]:
    status = _git(repo, "status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git(repo, "rev-parse", "HEAD"),
        "tag": _git(repo, "describe", "--tags", "--exact-match"),
        "dirty": bool(status) if status is not None else None,
    }


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_stage(cfg: Config, stage: str, extra: dict[str, Any] | None = None) -> Path:
    """Merge this stage's record into runs/<run_id>/config.json and return its path."""
    path = cfg.run_dir / "config.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    code_root = cfg.config_file.parent.parent
    data["run_id"] = cfg.run_id
    data["config"] = cfg.dump()
    data["code"] = git_info(code_root)
    data["dataset"] = {"root": str(cfg.dataset.root), **git_info(cfg.dataset.root)}
    data["host"] = {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()}
    data.setdefault("stages", {})[stage] = {
        "finished_at": now_utc(),
        "code_commit": data["code"]["commit"],
        **(extra or {}),
    }
    write_json(path, data)
    return path

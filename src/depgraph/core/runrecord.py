"""Where a result came from: the run record runs/<run_id>/config.json, the provenance fields of every stage's stats,
and which of a stage's recorded files have changed since."""

from __future__ import annotations

import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any

from depgraph.core.config import Config
from depgraph.core.files import changed_files, now_utc, sha256_file, write_json

# ---------------------------------------------------------------- run record
# runs/<run_id>/config.json: effective config, code commit and dataset folder (+ its git commit, if any).


def wrong_stage_files(cfg: Config, stats_name: str) -> list[str]:
    """Files that G2, G3 or G4 read or wrote and that are no longer the ones its stats record."""
    try:
        stats = json.loads(cfg.layout.stats(stats_name).read_text(encoding="utf-8"))
        return changed_files(cfg.layout.root, {**stats["inputs_sha256"], **stats["outputs_sha256"]})
    except (OSError, ValueError, KeyError) as e:  # no stats, or of a stage that stopped before it wrote its files
        return [f"{stats_name}.json has no record of its files ({type(e).__name__})"]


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


# ---------------------------------------------------------------- provenance (QA-023)
# Where a result came from: commits of this repository and of the dataset (`+dirty` when a tracked file differs),
# sha256 of the config and of the labels; paths relative to the repository (an absolute path names the user's
# folder). A value that cannot be read (no git, not a repository, no file) is None, never a guess.

REPO = Path(__file__).resolve().parents[3]  # src/depgraph/core/runrecord.py -> the repository


def git_commit(folder: Path) -> str | None:
    info = git_info(folder) if folder.is_dir() else {"commit": None}
    if info["commit"] is None:
        return None
    if folder.resolve() != REPO and _git(folder, "rev-parse", "--show-toplevel") == str(REPO):
        return None  # a data folder inside this repository (git-ignored): HEAD is the code's commit, not the data's
    return info["commit"] + ("+dirty" if info.get("dirty") else "")


def file_sha256(path: Path | None) -> str | None:
    return sha256_file(path) if path is not None and path.is_file() else None


def rel_path(path: Path | str | None) -> str | None:
    """`path` relative to the repository with `/` (`../kms-dataset/...` for a sibling folder); on another drive,
    where no relative path exists, the absolute path."""
    if path is None:
        return None
    try:
        return Path(os.path.relpath(Path(path).resolve(), REPO)).as_posix()
    except ValueError:
        return Path(path).as_posix()


def provenance(cfg: Config) -> dict[str, Any]:
    """The four provenance fields of a stage's stats header; a stage run's labels are the holdout links, if any."""
    return {
        "code_commit": git_commit(REPO),
        "dataset_commit": git_commit(cfg.dataset.root),
        "labels_sha256": file_sha256(cfg.dataset.holdout),
        "config_sha256": file_sha256(cfg.config_file),
    }


def record_stage(cfg: Config, stage: str, extra: dict[str, Any] | None = None) -> Path:
    """Merge this stage's record into runs/<run_id>/config.json and return its path."""
    path = cfg.run_dir / "config.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data["run_id"] = cfg.run_id
    data["config"] = cfg.dump()
    data["code"] = git_info(REPO)  # this code's repository, as provenance() says, wherever the config lives
    data["dataset"] = {"root": str(cfg.dataset.root), **git_info(cfg.dataset.root)}
    data["host"] = {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()}
    data.setdefault("stages", {})[stage] = {
        "finished_at": now_utc(),
        "code_commit": data["code"]["commit"],
        **(extra or {}),
    }
    write_json(path, data)
    return path

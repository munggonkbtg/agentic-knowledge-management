"""Helpers shared by the stages: loading the G1 nodes, progress lines, stage stats, the run record
runs/<run_id>/config.json and the descriptive statistics written into the stats."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import statistics
import subprocess
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError
from depgraph.shared.files import changed_files, now_utc, read_jsonl, sha256_file, write_json

log = logging.getLogger("depgraph")

PROGRESS_EVERY = 25  # calls between progress lines


MEASURED_DATA = "all values are counted from the data; nothing is estimated"
MEASURED_RUN = "all values are counted from this run; nothing is estimated"


def stats_header(cfg: Config, stage: str, measured: str, fingerprint: str | None = None) -> dict[str, Any]:
    """First keys of every stage's stats file: stage, run_id, created_at, [fingerprint,] measured, then where the
    result came from: code_commit, dataset_commit, labels_sha256, config_sha256 (decision 113)."""
    head: dict[str, Any] = {"stage": stage, "run_id": cfg.run_id, "created_at": now_utc()}
    if fingerprint is not None:
        head["fingerprint"] = fingerprint
    head["measured"] = measured
    head.update(provenance(cfg))
    return head


def load_nodes(cfg: Config, error: type[DepgraphError] = DepgraphError) -> dict[str, dict[str, Any]]:
    """G1 nodes of this run by node_id (in file order, which is node_id order). Stops if G1 has not run."""
    path = cfg.layout.nodes
    if not path.exists():
        raise error("STOP: nodes.jsonl not found; run g1 first")
    return {n["node_id"]: n for n in read_jsonl(path)}


def sections_of(nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Section nodes sorted by node_id."""
    return sorted((n for n in nodes.values() if n["node_type"] == "Section"), key=lambda n: n["node_id"])


def progress(tag: str, k: int, n: int, t0: float, detail: str = "") -> None:
    """Log `[tag] k/n calls, <detail>Ns` every PROGRESS_EVERY calls and at the last one."""
    if k % PROGRESS_EVERY == 0 or k == n:
        log.info("[%s] %d/%d calls, %s%.0fs", tag, k, n, detail, time.perf_counter() - t0)


def write_stage_stats(cfg: Config, name: str, run_name: str, stats: dict[str, Any]) -> None:
    """Write stats to output/<run_id>/stats/<name>.json and the run record runs/<run_id>/<run_name>.json."""
    write_json(cfg.layout.stats(name), stats)
    write_json(cfg.run_dir / f"{run_name}.json", stats)


# ---------------------------------------------------------------- run record
# runs/<run_id>/config.json: effective config, code commit and dataset folder (+ its git commit, if any).


def wrong_stage_files(cfg: Config, stats_name: str) -> list[str]:
    """Files that G2, G3 or G4 read or wrote and that are no longer the ones its stats record (decision 125)."""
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


# ---------------------------------------------------------------- provenance (QA-023, decision 113)
# Where a result came from: commits of this repository and of the dataset (`+dirty` when a tracked file differs),
# sha256 of the config and of the labels; paths relative to the repository (an absolute path names the user's
# folder). A value that cannot be read (no git, not a repository, no file) is None, never a guess.

REPO = Path(__file__).resolve().parents[3]  # src/depgraph/shared/common.py -> the repository


def git_commit(folder: Path) -> str | None:
    info = git_info(folder) if folder.is_dir() else {"commit": None}
    return None if info["commit"] is None else info["commit"] + ("+dirty" if info.get("dirty") else "")


def file_sha256(path: Path | None) -> str | None:
    return sha256_file(path) if path is not None and path.is_file() else None


def files_sha256(files: Iterable[Path], root: Path) -> str:
    """One sha256 over several files: their paths relative to `root` and their sha256, in path order."""
    lines = sorted(f"{p.relative_to(root).as_posix()} {sha256_file(p)}" for p in files)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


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


# ---------------------------------------------------------------- statistics
# Descriptive statistics written into the stage stats files (pure, deterministic).

TOKEN_HIST_BINS = (0, 20, 50, 100, 200, 512, 1024, 2048)


def quantiles(xs: Sequence[int]) -> dict[str, float]:
    """n, min, p10..p99, max and mean of `xs` (linear interpolation, 1 decimal); {} for no values."""
    if not xs:
        return {}
    s = sorted(xs)

    def q(p: float) -> float:
        k = (len(s) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)

    return {
        "n": len(s),
        "min": s[0],
        "p10": q(0.1),
        "p25": q(0.25),
        "p50": q(0.5),
        "p75": q(0.75),
        "p90": q(0.9),
        "p99": q(0.99),
        "max": s[-1],
        "mean": round(sum(s) / len(s), 1),
    }


def histogram(xs: Sequence[int], bins: Sequence[int] = TOKEN_HIST_BINS) -> dict[str, int]:
    """Counts per [bins[i], bins[i+1]) bucket plus an open last bucket `>=bins[-1]`."""
    out: dict[str, int] = {}
    for i, lo in enumerate(bins):
        hi = bins[i + 1] if i + 1 < len(bins) else None
        label = f"{lo}-{hi - 1}" if hi is not None else f">={lo}"
        out[label] = sum(1 for x in xs if x >= lo and (hi is None or x < hi))
    return out


def count_window_pairs(doc_sizes: Sequence[int], window: int) -> int:
    """Undirected within-document section pairs at most `window` positions apart (the number of G3 pairs)."""
    return sum(min(window, n - 1 - i) for n in doc_sizes for i in range(n))


def cross_document_ordered_pairs(doc_sizes: Sequence[int]) -> int:
    """Ordered section pairs whose two sections are in different documents."""
    n = sum(doc_sizes)
    return n * n - sum(k * k for k in doc_sizes)


def timing_stats(seconds: Sequence[float]) -> dict[str, float | None]:
    """Total, mean and median of per-call LLM seconds, as written into the G3/G4 stats."""
    secs = sorted(seconds)
    return {
        "llm_seconds_total": round(sum(secs), 1),
        "seconds_per_call_mean": round(sum(secs) / len(secs), 2) if secs else None,
        "seconds_per_call_median": round(statistics.median(secs), 2) if secs else None,
    }

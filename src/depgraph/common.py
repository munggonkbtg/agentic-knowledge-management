"""Helpers shared by the stages: loading the G1 nodes, stop rules, progress lines, stage stats and the
descriptive statistics written into them."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from typing import Any

from depgraph.config import Config
from depgraph.errors import DepgraphError
from depgraph.files import now_utc, read_jsonl, write_json

log = logging.getLogger("depgraph")

PROGRESS_EVERY = 25  # calls between progress lines


MEASURED_DATA = "all values are counted from the data; nothing is estimated"
MEASURED_RUN = "all values are counted from this run; nothing is estimated"


def stats_header(cfg: Config, stage: str, measured: str, fingerprint: str | None = None) -> dict[str, Any]:
    """First keys of every stage's stats file: stage, run_id, created_at, [fingerprint,] measured."""
    head: dict[str, Any] = {"stage": stage, "run_id": cfg.run_id, "created_at": now_utc()}
    if fingerprint is not None:
        head["fingerprint"] = fingerprint
    head["measured"] = measured
    return head


def load_nodes(cfg: Config, error: type[DepgraphError] = DepgraphError) -> dict[str, dict[str, Any]]:
    """G1 nodes of this run by node_id (in file order, which is node_id order). Stops if G1 has not run."""
    path = cfg.out_dir / "nodes.jsonl"
    if not path.exists():
        raise error("STOP: nodes.jsonl not found; run g1 first")
    return {n["node_id"]: n for n in read_jsonl(path)}


def sections_of(nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Section nodes sorted by node_id."""
    return sorted((n for n in nodes.values() if n["node_type"] == "Section"), key=lambda n: n["node_id"])


def stop_check_at(total: int, cfg: Config) -> int:
    """Call number after which the stop rule is checked: `depends.stop_check_calls`, or every call when a step has
    fewer (decision 60; before, a step with fewer calls was never checked)."""
    return min(total, cfg.depends.stop_check_calls)


def stop_rule_hit(rates: dict[str, Any], cfg: Config, after_calls: int) -> dict[str, Any] | None:
    """The plan's stop rule for DEPENDS judgements (decisions #24, #32, #60): after the first
    `stop_check_at()` calls, stop when parse failures or missing evidence exceed `depends.stop_max_rate`.

    `rates` is `failure_rates()` of those calls. Returns the stop record, or None to go on."""
    lim = cfg.depends.stop_max_rate
    if rates["parse_error_rate"] > lim or rates["evidence_missing_rate"] > lim:
        return {"after_calls": after_calls, "limit": lim, **rates}
    return None


def progress(tag: str, k: int, n: int, t0: float, detail: str = "") -> None:
    """Log `[tag] k/n calls, <detail>Ns` every PROGRESS_EVERY calls and at the last one."""
    if k % PROGRESS_EVERY == 0 or k == n:
        log.info("[%s] %d/%d calls, %s%.0fs", tag, k, n, detail, time.perf_counter() - t0)


def write_stage_stats(cfg: Config, name: str, run_name: str, stats: dict[str, Any]) -> None:
    """Write stats to output/<run_id>/stats/<name>.json and the run record runs/<run_id>/<run_name>.json."""
    write_json(cfg.out_dir / "stats" / f"{name}.json", stats)
    write_json(cfg.run_dir / f"{run_name}.json", stats)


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
    """Total, mean and (upper) median of per-call LLM seconds, as written into the G3/G4 stats."""
    secs = sorted(seconds)
    return {
        "llm_seconds_total": round(sum(secs), 1),
        "seconds_per_call_mean": round(sum(secs) / len(secs), 2) if secs else None,
        "seconds_per_call_median": secs[len(secs) // 2] if secs else None,
    }

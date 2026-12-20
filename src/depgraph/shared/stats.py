"""Descriptive statistics written into the stage stats files (pure, deterministic)."""

from __future__ import annotations

import statistics
from collections.abc import Sequence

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

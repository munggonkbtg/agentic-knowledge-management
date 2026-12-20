"""RELATED selection rules: which stored pairs a criterion such as `top_k:5` keeps.

Shared by G2 (stats per criterion, validation of `related.load_criterion`) and G5 (which RELATED edges to load).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Pair = dict[str, Any]  # {"source", "target", "cosine", "rank_source", "rank_target", "cross_rank_*"}
Rule = Callable[[Pair], bool]


def min_rank(p: Pair) -> int | None:
    """Best neighbour rank of the pair from either endpoint (None = beyond the stored top_k)."""
    rs = [r for r in (p["rank_source"], p["rank_target"]) if r is not None]
    return min(rs) if rs else None


def criteria(thresholds: list[float], top_k: list[int]) -> dict[str, Rule]:
    """Every selection rule the researcher can choose from, by name (also the load_criterion syntax)."""
    out: dict[str, Rule] = {}
    for t in sorted(thresholds):
        out[f"cosine:{t:.2f}"] = _cosine_at_least(t)
    for k in sorted(top_k):
        out[f"top_k:{k}"] = _within_top_k(k)
        out[f"mutual_top_k:{k}"] = _mutual_top_k(k)
        out[f"cross_top_k:{k}"] = _cross_top_k(k)
        for t in sorted(thresholds):  # a neighbour that is also close enough: top_k alone links every section
            out[f"top_k:{k}+cosine:{t:.2f}"] = _both(_within_top_k(k), _cosine_at_least(t))
    return out


def _both(a: Rule, b: Rule) -> Rule:
    return lambda p: a(p) and b(p)


def _cosine_at_least(t: float) -> Rule:
    return lambda p: p["cosine"] >= t


def _within_top_k(k: int) -> Rule:
    return lambda p: (min_rank(p) or k + 1) <= k


def _mutual_top_k(k: int) -> Rule:
    return lambda p: (p["rank_source"] or k + 1) <= k and (p["rank_target"] or k + 1) <= k


def _cross_top_k(k: int) -> Rule:
    """Within k nearest among other documents' sections, from either side (edges before g2 of that
    decision have no cross ranks and never pass)."""
    return lambda p: any(r is not None and r <= k for r in (p.get("cross_rank_source"), p.get("cross_rank_target")))


def check_load_criterion(load_criterion: str | None, rules: dict[str, Rule]) -> str | None:
    """None if `load_criterion` is unset or a known rule name, else the STOP message to raise."""
    if load_criterion is None or load_criterion in rules:
        return None
    return f"STOP: related.load_criterion {load_criterion!r} is not one of {sorted(rules)}"

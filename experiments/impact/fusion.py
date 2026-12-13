"""Reciprocal rank fusion (Cormack et al. 2009): sum over methods of 1 / (k + rank). The strongest baseline here
that uses no graph is RRF of BM25 and embed (k = 60, the paper's value, not tuned).

A candidate a method does not rank adds nothing for that method.
"""

from __future__ import annotations

from collections.abc import Sequence

from impact.harness import Method, rank


def rrf(rankings: Sequence[Sequence[str]], k: int = 60) -> dict[str, float]:
    out: dict[str, float] = {}
    for ranked in rankings:
        for r, s in enumerate(ranked, 1):
            out[s] = out.get(s, 0.0) + 1.0 / (k + r)
    return out


def rrf_method(methods: Sequence[Method], k: int = 60) -> Method:
    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        return rrf([rank(m(query, candidates), candidates) for m in methods], k)

    return run

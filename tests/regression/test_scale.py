"""D / QA-018: memory of G2's similarity step grows with the square of the section count."""

from __future__ import annotations

import tracemalloc

import numpy as np
import pytest

from depgraph.clients.embedding import cosine_matrix
from depgraph.pipeline.g2_related import select_pairs


def peak_mb(n: int) -> float:
    v = np.random.default_rng(0).standard_normal((n, 64)).astype(np.float32)
    ids = [f"d{i // 10}#s{i}" for i in range(n)]
    tracemalloc.start()
    sims = cosine_matrix(v)
    _ = sims[np.triu_indices(n, k=1)]  # as run_g2 does for its histogram
    select_pairs(ids, sims, 0.95, 5, [i.split("#")[0] for i in ids])
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak / 2**20


@pytest.mark.xfail(strict=True, reason="QA-018")
def test_g2_memory_does_not_grow_with_the_square_of_sections() -> None:
    """Measured on this laptop: 1000 -> 19 MB, 4158 (K8s) -> 330 MB, 8000 -> 1.2 GB, so ~33 GB at 10x. Correct:
    doubling the sections at most ~2.5x the peak (blocked / top-k search instead of a dense float64 n×n)."""
    assert peak_mb(1600) / peak_mb(800) < 2.5

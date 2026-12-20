"""Unit tests for G2 helpers (no model download: embeddings are synthetic)."""

from __future__ import annotations

import numpy as np
import pytest

from depgraph.clients.embedding import cosine_matrix
from depgraph.graph.related import criteria
from depgraph.graph.schemas import Edge, edge_id
from depgraph.pipeline.g2_related import (
    _fingerprint,
    cosine_histogram,
    criterion_stats,
    neighbour_ranks,
    review_bands,
    sample_bands,
    select_pairs,
)

IDS = ["s3", "s1", "s2", "s4"]  # deliberately not sorted
# s3 == s4 (cosine 1), s1 close to both, s2 orthogonal to s3/s4
EMB = np.array([[1.0, 0.0], [0.7, 0.3], [0.0, 1.0], [1.0, 0.0]])


def pairs_by_key(pairs):
    return {(p["source"], p["target"]): p for p in pairs}


def test_cosine_symmetric_unit_diagonal():
    s = cosine_matrix(EMB)
    assert np.allclose(s, s.T)
    assert np.allclose(np.diag(s), 1.0)


def test_neighbour_ranks_exclude_self_and_break_ties_by_id():
    r = neighbour_ranks(IDS, cosine_matrix(EMB), 2)
    # s1 (index 1): s3 and s4 tie at the same cosine -> s3 before s4 by node_id
    assert r[(1, 0)] == 1 and r[(1, 3)] == 2
    assert all(i != j for i, j in r)


def test_select_pairs_union_of_cosine_and_top_k():
    sims = cosine_matrix(EMB)
    by_cos = pairs_by_key(select_pairs(IDS, sims, 0.99, 0))  # top_k 0: cosine only
    assert set(by_cos) == {("s3", "s4")}
    p = pairs_by_key(select_pairs(IDS, sims, 0.99, 1))
    # s2's nearest neighbour is s1 (only non-orthogonal one) -> kept by top-k although cosine is low
    assert ("s1", "s2") in p
    assert p[("s1", "s2")]["rank_target"] == 1  # rank of s1 in s2's list
    assert all(a < b for a, b in p)


def test_criteria_filter_union_and_mutual():
    pairs = select_pairs(IDS, cosine_matrix(EMB), 0.99, 1)
    rules = criteria([0.99], [1])
    keep = {name: {(p["source"], p["target"]) for p in pairs if rule(p)} for name, rule in rules.items()}
    assert keep["cosine:0.99"] == {("s3", "s4")}
    assert ("s1", "s2") in keep["top_k:1"]
    assert ("s1", "s2") not in keep["mutual_top_k:1"]  # s2 is not s1's nearest
    assert ("s3", "s4") in keep["mutual_top_k:1"]
    # top_k AND cosine: a nearest neighbour below the floor is dropped
    assert keep["top_k:1+cosine:0.99"] == keep["top_k:1"] & keep["cosine:0.99"]
    assert ("s1", "s2") not in keep["top_k:1+cosine:0.99"]


def test_cross_ranks_and_cross_top_k():
    groups = ["b", "a", "a", "b"]  # s3, s1, s2, s4: s3 and s4 share a document
    sims = cosine_matrix(EMB)
    cross = neighbour_ranks(IDS, sims, 1, groups)
    assert cross[(0, 1)] == 1  # s3's nearest in another document is s1, not its twin s4
    assert (0, 3) not in cross
    p = pairs_by_key(select_pairs(IDS, sims, 0.99, 1, groups))
    assert p[("s3", "s4")]["cross_rank_source"] is None  # same document: no cross rank
    keep = {k for k, v in p.items() if criteria([0.99], [1])["cross_top_k:1"](v)}
    assert keep and all(k[0] in ("s1", "s2") or k[1] in ("s1", "s2") for k in keep)
    assert ("s3", "s4") not in keep
    assert not criteria([0.99], [1])["cross_top_k:1"]({"cosine": 1.0, "rank_source": 1, "rank_target": 1})


def test_criterion_stats_counts_isolated_nodes():
    pairs = select_pairs(IDS, cosine_matrix(EMB), 0.99, 1)
    doc_of = {"s1": "a", "s2": "a", "s3": "b", "s4": "b"}
    st = criterion_stats(pairs, doc_of, criteria([0.99], [1]))
    assert st["cosine:0.99"]["edges"] == 1 and st["cosine:0.99"]["nodes_without_edge"] == 2
    assert st["cosine:0.99"]["within_document"] == 1


def test_cosine_histogram_keeps_values_above_one():
    assert sum(cosine_histogram(np.array([0.5, 1.0000000000000002]), 0.05).values()) == 2


def test_related_edge_schema_requires_undirected_sorted():
    Edge(
        edge_id=edge_id("RELATED", "s1", "s3"),
        edge_type="RELATED",
        source="s1",
        target="s3",
        cross_document=False,
        directed=False,
        method="embedding_cosine_topk",
        run_id="r",
        attrs={"cosine": 0.99},
    )
    with pytest.raises(ValueError):
        Edge(
            edge_id=edge_id("RELATED", "s3", "s1"),
            edge_type="RELATED",
            source="s3",
            target="s1",
            cross_document=False,
            directed=False,
            method="embedding_cosine_topk",
            run_id="r",
            attrs={},
        )


def test_bands_disjoint_and_sampling_deterministic():
    labels = [lbl for lbl, _ in review_bands([0.92, 0.90], [10, 5])]
    assert labels == ["cosine [0.90,0.92)", "cosine [0.92,1.00]", "rank 1-5", "rank 6-10"]
    pairs = [
        {
            "source": f"a{i:03d}",
            "target": f"b{i:03d}",
            "cosine": 0.85 + i / 1000,
            "rank_source": (i % 10) + 1,
            "rank_target": None,
        }
        for i in range(150)
    ]
    s1 = sample_bands(pairs, [0.90, 0.92], [5, 10], 20, seed=13)
    s2 = sample_bands(list(reversed(pairs)), [0.90, 0.92], [5, 10], 20, seed=13)
    assert s1 == s2
    by_band = {}
    for r in s1:
        by_band.setdefault(r["band"], []).append(r)
    assert all(len(v) == 20 for v in by_band.values())
    assert all(r["rank_source"] <= 5 for r in by_band["rank 1-5"])
    assert all(6 <= r["rank_source"] <= 10 for r in by_band["rank 6-10"])


def test_fingerprint_changes_with_every_vector_setting(make_config):
    """G2 reuses embeddings.npy only on an equal fingerprint, so each setting that changes the vectors must be in it."""
    sections = [{"node_id": "a#1", "content_hash": "h"}]
    base = _fingerprint(make_config(), sections)
    for change in ({"dtype": "float32"}, {"model": "x/y"}, {"revision": "r"}, {"prefix": "p"}, {"max_tokens": 1024}):
        assert _fingerprint(make_config(embedding=change), sections) != base, change
    assert _fingerprint(make_config(embedding={"batch_size": 64}), sections) == base  # does not change vectors

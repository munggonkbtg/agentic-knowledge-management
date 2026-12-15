"""F4: the impact metrics against values worked out by hand."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiments"))
from impact.fusion import rrf  # noqa: E402
from impact.harness import rank, score_ranking  # noqa: E402

DOC = {"a": "D1", "b": "D1", "c": "D2", "d": "D2", "e": "D2", "f": "D2", "z": "D3"}


def test_score_ranking_by_hand() -> None:
    # gold b (rank 2), f (rank 6), z (never ranked); gold docs D1, D2, D3; ranked docs D1 (via a), D2 (via c)
    s = score_ranking(["a", "b", "c", "d", "e", "f"], frozenset({"b", "f", "z"}), DOC)
    assert s["reciprocal_rank"] == 0.5 and s["rank_all_found"] is None
    assert (s["recall@5"], s["recall@10"]) == (0.3333, 0.6667)
    assert (s["precision@5"], s["precision@10"]) == (0.2, 0.2)
    assert (s["doc_recall@5"], s["doc_recall@50"]) == (0.6667, 0.6667)
    assert (s["gold_sections"], s["gold_docs"], s["ranked"]) == (3, 3, 6)


def test_all_found_and_boundaries() -> None:
    ranked = [f"x{i}" for i in range(4)] + ["b"]  # b exactly at rank 5
    doc = {**{f"x{i}": "D9" for i in range(4)}, "b": "D1"}
    s = score_ranking(ranked, frozenset({"b"}), doc)
    assert s["recall@5"] == 1.0 and s["rank_all_found"] == 5 and s["reciprocal_rank"] == 0.2


def test_rank_ties_by_id_and_drops_non_candidates() -> None:
    assert rank({"b": 1.0, "a": 1.0, "c": 2.0, "q": 9.0}, ["a", "b", "c"]) == ["c", "a", "b"]


def test_rrf_by_hand() -> None:
    got = rrf([["a", "b"], ["b", "c"]], k=60)
    assert got == pytest.approx({"a": 1 / 61, "b": 1 / 62 + 1 / 61, "c": 1 / 62})


def test_doc_recall_counts_a_document_at_its_best_section() -> None:
    ranked = [f"s{i}" for i in range(7)]  # one section per document; the gold document comes 6th
    doc = {f"s{i}": f"D{i}" for i in range(7)}
    s = score_ranking(ranked, frozenset({"s5"}), doc)
    assert (s["doc_recall@5"], s["doc_recall@10"]) == (0.0, 1.0)

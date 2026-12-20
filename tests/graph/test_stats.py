"""common stats helpers and related: the numbers written into stage stats and the RELATED rules."""

from __future__ import annotations

import random

import pytest

from depgraph.graph.related import check_load_criterion, criteria, min_rank
from depgraph.graph.stats import count_window_pairs, cross_document_ordered_pairs, histogram, quantiles, timing_stats
from depgraph.pipeline.depends import window_pairs


def test_quantiles_known_values():
    q = quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert q["n"] == 10 and q["min"] == 1 and q["max"] == 10 and q["mean"] == 5.5
    assert q["p50"] == 5.5 and q["p10"] == 1.9
    assert quantiles([]) == {}


def test_histogram_buckets_cover_every_value():
    xs = [0, 19, 20, 511, 512, 5000]
    h = histogram(xs, (0, 20, 512))
    assert h == {"0-19": 2, "20-511": 2, ">=512": 2}
    assert sum(histogram(xs).values()) == len(xs)


def test_count_window_pairs_matches_the_g3_pair_list():
    """G0 predicts the number of G3 calls: equal to what G3 builds when no section is nested or short
    (otherwise an upper bound)."""
    rng = random.Random(13)
    sections = [
        {"node_id": f"d{d}#{i}", "doc_id": f"d{d}", "order": i} for d in range(6) for i in range(rng.randint(1, 9))
    ]
    sizes = [sum(s["doc_id"] == f"d{d}" for s in sections) for d in range(6)]
    for window in (1, 2, 5):
        assert 2 * count_window_pairs(sizes, window) == len(window_pairs(sections, window))


def test_cross_document_ordered_pairs():
    assert cross_document_ordered_pairs([2, 3]) == 2 * 3 * 2
    assert cross_document_ordered_pairs([4]) == 0


def test_timing_stats():
    assert timing_stats([3.0, 1.0, 2.0]) == {
        "llm_seconds_total": 6.0,
        "seconds_per_call_mean": 2.0,
        "seconds_per_call_median": 2.0,
    }
    assert timing_stats([1.0, 2.0, 3.0, 10.0])["seconds_per_call_median"] == 2.5  # not the upper middle, 3.0
    assert timing_stats([])["seconds_per_call_mean"] is None


@pytest.mark.parametrize(
    ("pair", "expected"),
    [
        ({"cosine": 0.95, "rank_source": 2, "rank_target": None}, {"cosine:0.90", "top_k:5", "top_k:5+cosine:0.90"}),
        ({"cosine": 0.80, "rank_source": 3, "rank_target": 4}, {"top_k:5", "mutual_top_k:5"}),
        ({"cosine": 0.80, "rank_source": None, "rank_target": None}, set()),
    ],
)
def test_related_criteria(pair: dict, expected: set[str]):
    rules = criteria([0.9], [5])
    assert set(rules) == {"cosine:0.90", "top_k:5", "mutual_top_k:5", "cross_top_k:5", "top_k:5+cosine:0.90"}
    assert {name for name, rule in rules.items() if rule(pair)} == expected


def test_min_rank_and_load_criterion_check():
    assert min_rank({"rank_source": 7, "rank_target": 3}) == 3
    assert min_rank({"rank_source": None, "rank_target": None}) is None
    rules = criteria([0.9], [5])
    assert check_load_criterion(None, rules) is None and check_load_criterion("top_k:5", rules) is None
    assert "not one of" in (check_load_criterion("top_k:50", rules) or "")

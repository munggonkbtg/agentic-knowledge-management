"""Unit tests for the model-check report maths (no LLM)."""

from __future__ import annotations

from depgraph.errors import DepgraphError
from depgraph.model_check.run import cohen_kappa, score, unstable_pairs


def test_score_counts_edge_as_positive_and_skips_unsure():
    gold = {"p1": "yes", "p2": "yes", "p3": "no", "p4": "no", "p5": "unsure", "p6": ""}
    pred = {"p1": "edge", "p2": "yes_evidence_missing", "p3": "edge", "p4": "no", "p5": "edge", "p6": "edge"}
    s = score(gold, pred)
    assert (s["tp"], s["fn"], s["fp"], s["tn"], s["scored"]) == (1, 1, 1, 1, 4)
    assert s["precision"] == 0.5 and s["recall"] == 0.5 and s["accuracy"] == 0.5


def test_score_without_positives():
    s = score({"p1": "no"}, {"p1": "no"})
    assert s["precision"] is None and s["recall"] is None and s["accuracy"] == 1.0


def test_cohen_kappa_known_values():
    a = {f"p{i}": lab for i, lab in enumerate(["yes"] * 5 + ["no"] * 5)}
    assert cohen_kappa(a, dict(a))["kappa"] == 1.0
    b = {f"p{i}": lab for i, lab in enumerate(["yes", "yes", "yes", "no", "no", "no", "no", "no", "yes", "yes"])}
    k = cohen_kappa(a, b)  # 6/10 agree, expected 0.5 -> kappa 0.2
    assert k["observed_agreement"] == 0.6 and k["kappa"] == 0.2
    assert cohen_kappa({"p1": ""}, {"p1": "yes"})["n"] == 0


def test_unstable_pairs():
    r = [{"a": "edge", "b": "no"}, {"a": "edge", "b": "edge"}, {"a": "edge", "b": "no"}]
    assert unstable_pairs(r) == ["b"]
    assert unstable_pairs(r[:1]) == []


def test_merge_gold_and_score_by_group():
    import pytest

    from depgraph.model_check.run import merge_gold, score_by_group

    gold = merge_gold({"mc-01": "yes", "mc-02": "no"}, {"batch2_sheet.csv": {"mc-03": "yes", "mc-04": ""}})
    assert gold == {"mc-01": "yes", "mc-02": "no", "mc-03": "yes", "mc-04": ""}
    with pytest.raises(DepgraphError):
        merge_gold({"mc-01": "yes"}, {"b": {"mc-01": "no"}})
    pred = {"mc-01": "edge", "mc-02": "edge", "mc-03": "no", "mc-04": "edge"}
    by = score_by_group(
        gold, pred, {"mc-01": "g3_window", "mc-02": "g4_candidate", "mc-03": "g3_window", "mc-04": "g4_candidate"}
    )
    assert (by["g3_window"]["tp"], by["g3_window"]["fn"], by["g3_window"]["precision"]) == (1, 1, 1.0)
    assert (by["g4_candidate"]["fp"], by["g4_candidate"]["scored"], by["g4_candidate"]["precision"]) == (1, 1, 0.0)

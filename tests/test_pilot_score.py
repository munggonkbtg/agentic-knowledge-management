"""experiments/impact/pilot_score.py on made-up system outputs with hand-computed scores."""

from __future__ import annotations

from typing import Any

import pytest

from impact.pilot_score import bootstrap, confusion, markdown, score_event, stats, summarise, summarise_all

P = "content/en/docs/"


def _units() -> dict[str, dict[str, Any]]:
    units: dict[str, dict[str, Any]] = {}
    for doc in ("a.md", "b.md", "c.md", "dest.md"):
        for sec in ("s1", "s2"):
            sid = f"{P}{doc}#{sec}"
            units[sid] = {"unit_id": sid, "unit_type": "section", "doc_id": P + doc, "parent_id": P + doc}
            for block in ("p1", "l2"):
                units[f"{sid}#{block}"] = {"unit_id": f"{sid}#{block}", "unit_type": "paragraph", "doc_id": P + doc,
                                           "parent_id": sid}  # fmt: skip
    return units


def _event(eid: str, cls: str, must: list[str], quiet: list[str] = (), docs: list[str] = (), split: str = "dev",
           quality: str = "human-verified") -> dict[str, Any]:  # fmt: skip
    return {"event_id": eid, "expected": {
        "document_path_in_kb": "kubernetes/docs/dest.md", "expected_classification": cls, "split": split,
        "label_quality": quality, "must_flag_units": [P + u for u in must],
        "related_units_not_to_change": [P + u for u in quiet],
        "must_flag_documents": ["kubernetes/docs/" + d for d in docs],
    }}  # fmt: skip


def _result(eid: str, ids: list[str], **more: Any) -> dict[str, Any]:
    return {"event_id": eid, "affected": [{"unit_id": P + i, "score": 1.0} for i in ids], **more}


def test_score_event_by_hand() -> None:
    # must-flag blocks in a#s1 (two blocks, one section), b#s2 and the destination page (never counted);
    # not-to-change in c#s1 and in a#s1 (also must-flag, so not a false alarm)
    e = _event("e1", "superseding", ["a.md#s1#p1", "a.md#s1#l2", "b.md#s2#p1", "dest.md#s1#p1"],
               quiet=["c.md#s1#p1", "a.md#s1#p1"], docs=["a.md", "b.md", "dest.md"])  # fmt: skip
    r = score_event(
        e, _result("e1", ["c.md#s1", "a.md#s1", "c.md#s2", "a.md#s2"], classification="conflicting"), _units()
    )
    assert r["gold"] == 2 and r["returned"] == 4
    assert r["recall"] == 0.5 and r["precision"] == 0.25
    assert r["recall@5"] == 0.5 and r["recall@20"] == 0.5
    assert r["doc_recall"] == 0.5  # a.md found, b.md not
    assert r["false_alarms"] == 1 and r["false_alarm_share"] == 1.0 and r["not_to_change_also_must_flag"] == 1
    assert (r["classified"], r["predicted"], r["expected_classification"]) == (True, "conflicting", "superseding")
    assert (r["split"], r["label_quality"]) == ("dev", "human-verified")


def test_recall_at_k_cuts_the_list() -> None:
    e = _event("e1", "conflicting", ["b.md#s2#p1"], docs=["b.md"])
    ids = ["a.md#s1", "a.md#s2", "c.md#s1", "c.md#s2", "b.md#s1", "b.md#s2"]
    r = score_event(e, _result("e1", ids), _units())
    assert r["recall@5"] == 0.0 and r["recall@10"] == 1.0 and r["recall"] == 1.0
    assert r["precision"] == pytest.approx(1 / 6) and r["doc_recall"] == 1.0
    assert r["false_alarms"] is None and r["classified"] is False


def test_event_without_labels_or_output() -> None:
    additive = _event("e1", "additive", [])
    r = score_event(additive, _result("e1", ["a.md#s1"]), _units())
    assert r["recall"] is None and r["doc_recall"] is None and r["precision"] == 0.0 and r["returned"] == 1
    r = score_event(additive, _result("e1", []), _units())
    assert r["precision"] is None and r["returned"] == 0


def _rows() -> list[dict[str, Any]]:
    u = _units()
    made = [  # (expected, predicted, must-flag, returned)
        ("additive", "additive", [], []),
        ("additive", "superseding", [], ["a.md#s1"]),
        ("superseding", "superseding", ["a.md#s1#p1"], ["a.md#s1"]),
        ("superseding", "superseding", ["a.md#s1#p1", "b.md#s1#p1"], ["a.md#s1", "c.md#s1"]),
        ("conflicting", None, ["a.md#s1#p1"], ["c.md#s1"]),
        ("conflicting", "conflicting", ["a.md#s1#p1"], ["a.md#s1"]),
    ]
    return [
        score_event(
            _event(f"e{i}", exp, must, split="dev" if i % 2 else "test"), _result(f"e{i}", got, classification=pred), u
        )
        for i, (exp, pred, must, got) in enumerate(made)
    ]


def test_stats_confusion_and_f1_by_hand() -> None:
    rows = _rows()
    s = stats(rows)
    assert s["recall"] == pytest.approx((1 + 0.5 + 0 + 1) / 4)  # the two additive events have no labels
    assert s["precision"] == pytest.approx((0 + 1 + 0.5 + 0 + 1) / 5)  # the event that returned nothing is left out
    assert s["returned"] == pytest.approx(6 / 6)
    assert s["accuracy"] == pytest.approx(4 / 6)
    assert s["f1_additive"] == pytest.approx(2 * 1 / (2 + 1))
    assert s["f1_superseding"] == pytest.approx(2 * 2 / (2 + 3))
    assert s["f1_conflicting"] == pytest.approx(2 * 1 / (2 + 1))
    assert s["macro_f1"] == pytest.approx((2 / 3 + 4 / 5 + 2 / 3) / 3)
    assert confusion(rows) == {
        "additive": {"additive": 1, "superseding": 1, "conflicting": 0, "none": 0},
        "superseding": {"additive": 0, "superseding": 2, "conflicting": 0, "none": 0},
        "conflicting": {"additive": 0, "superseding": 0, "conflicting": 1, "none": 1},
    }


def test_summary_intervals_breakdowns_and_table() -> None:
    rows = _rows()
    s = summarise(rows, seed=13)
    assert s["events"] == 6 and s["events_with_labels"] == 4
    assert s["recall"]["value"] == 0.625 and s["recall"]["n"] == 4 and s["accuracy"]["n"] == 6
    lo, hi = s["recall"]["ci95"]
    assert 0 <= lo <= 0.625 <= hi <= 1
    assert summarise(rows, seed=13) == s  # the seed fixes the intervals
    every = summarise_all(rows)
    assert {"all", "split=dev", "split=test", "expected_classification=additive", "expected_classification=superseding",
            "expected_classification=conflicting", "label_quality=human-verified"} == set(every)  # fmt: skip
    assert every["expected_classification=additive"]["recall"]["value"] is None
    assert every["split=dev"]["events"] == 3
    text = markdown({"graph": every})
    assert "| graph | 6 | 4 | 0.62 [" in text and "| conflicting | 0 | 0 | 1 | 1 |" in text


def test_without_classifier_no_classification_numbers() -> None:
    e = _event("e1", "conflicting", ["a.md#s1#p1"])
    s = summarise([score_event(e, _result("e1", ["a.md#s1"]), _units())])
    assert "accuracy" not in s and "confusion" not in s and s["recall"]["value"] == 1.0


def test_bootstrap_of_a_constant_is_that_constant() -> None:
    rows = [{"v": 1.0}, {"v": 1.0}]
    assert bootstrap(rows, lambda rs: {"m": sum(r["v"] for r in rs) / len(rs), "x": None}, seed=1, n=50) == {
        "m": [1.0, 1.0]
    }

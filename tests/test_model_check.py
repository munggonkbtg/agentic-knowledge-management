"""Unit tests for the model-check sheet: sampling, hiding the group, never overwriting labels."""

from __future__ import annotations

import csv

import pytest

from depgraph.errors import DepgraphError
from depgraph.model_check.sheet import SHEET_COLS, _has_labels, sample_pairs, write_sheet


def sec(doc, i, tokens=100):
    return {
        "node_id": f"{doc}#s{i}",
        "doc_id": doc,
        "order": i,
        "n_tokens": tokens,
        "heading_path": [doc, f"s{i}"],
        "text": f"text {doc} {i}",
        "node_type": "Section",
    }


SECTIONS = [sec(d, i) for d in ("a.md", "b.md", "c.md") for i in range(8)] + [sec("a.md", 99, tokens=3)]
CANDS = [
    {"source": f"a.md#s{i}", "target": f"b.md#s{j}", "matched_term": "pod", "match": "exact", "score": 1.0}
    for i in range(8)
    for j in range(3)
] + [{"source": "a.md#s99", "target": "b.md#s0", "matched_term": "x", "match": "exact", "score": 1.0}]


def test_groups_sizes_unique_and_seeded():
    p1 = sample_pairs(SECTIONS, CANDS, window=2, per_group=10, seed=13, min_tokens=20)
    p2 = sample_pairs(list(reversed(SECTIONS)), list(reversed(CANDS)), window=2, per_group=10, seed=13, min_tokens=20)
    assert p1 == p2
    assert [sum(p["group"] == g for p in p1) for g in ("g4_candidate", "g3_window", "random")] == [10, 10, 10]
    keys = [(p["source"], p["target"]) for p in p1]
    assert len(keys) == len(set(keys))
    assert sorted(p["pair_id"] for p in p1) == [f"mc-{i:02d}" for i in range(1, 31)]


def test_short_sections_left_out_and_window_pairs_same_doc():
    pairs = sample_pairs(SECTIONS, CANDS, window=2, per_group=10, seed=13, min_tokens=20)
    assert not any("s99" in p["source"] or "s99" in p["target"] for p in pairs)
    for p in pairs:
        if p["group"] == "g3_window":
            assert p["source"].split("#")[0] == p["target"].split("#")[0]
            assert 1 <= p["window_distance"] <= 2


def test_sheet_hides_group_and_term(tmp_path):
    pairs = sample_pairs(SECTIONS, CANDS, window=2, per_group=2, seed=13, min_tokens=20)
    nodes = {s["node_id"]: s for s in SECTIONS} | {
        d: {"heading_path": [d.upper()], "text": "whole page"} for d in ("a.md", "b.md", "c.md")
    }
    path = tmp_path / "sheet.csv"
    write_sheet(path, sorted(pairs, key=lambda p: p["pair_id"]), nodes)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == SHEET_COLS
    assert all(r["label"] == "" for r in rows)
    text = path.read_text(encoding="utf-8-sig")
    assert "g4_candidate" not in text and "matched_term" not in text and "whole page" not in text
    assert not _has_labels(path)
    rows[0]["label"] = "yes"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SHEET_COLS)
        w.writeheader()
        w.writerows(rows)
    assert _has_labels(path)


@pytest.mark.parametrize("n", [0, 1])
def test_small_pools_do_not_fail(n):
    pairs = sample_pairs(SECTIONS[:n], [], window=2, per_group=10, seed=13, min_tokens=20)
    assert pairs == []


def test_extra_batch_adds_new_pairs_only_and_is_seeded():
    from depgraph.model_check.sheet import sample_extra

    first = sample_pairs(SECTIONS, CANDS, window=2, per_group=5, seed=13, min_tokens=20)
    extra = {"g4_candidate": 4, "g3_window": 6}
    e1 = sample_extra(SECTIONS, CANDS, 2, extra, 13, 20, first)
    e2 = sample_extra(list(reversed(SECTIONS)), list(reversed(CANDS)), 2, extra, 13, 20, first)
    assert e1 == e2
    assert [sum(p["group"] == g for p in e1) for g in ("g4_candidate", "g3_window", "random")] == [4, 6, 0]
    old = {(p["source"], p["target"]) for p in first}
    assert not old & {(p["source"], p["target"]) for p in e1}
    assert sorted(p["pair_id"] for p in e1) == [f"mc-{i:02d}" for i in range(16, 26)]
    assert all(p["batch"] == 2 for p in e1)
    with pytest.raises(DepgraphError):
        sample_extra(SECTIONS, CANDS, 2, {"random": 5}, 13, 20, first)


def test_later_batches_found_in_pairs_or_meta(tmp_path):
    import json

    from depgraph.model_check.sheet import later_batches

    assert later_batches(tmp_path) == []
    (tmp_path / "pairs.jsonl").write_text(
        json.dumps({"pair_id": "mc-01"}) + "\n" + json.dumps({"pair_id": "mc-31", "batch": 2}) + "\n", encoding="utf-8"
    )
    assert later_batches(tmp_path) == [2]
    (tmp_path / "pairs.jsonl").write_text(json.dumps({"pair_id": "mc-01"}) + "\n", encoding="utf-8")
    assert later_batches(tmp_path) == []
    (tmp_path / "sheet_meta.json").write_text(json.dumps({"batches": {"3": {}}}), encoding="utf-8")
    assert later_batches(tmp_path) == [3]

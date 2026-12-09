"""Unit tests for G5 row building and edge selection (no database needed)."""

from __future__ import annotations

import json

import pytest

from depgraph.core.errors import SetupError
from depgraph.core.layout import RunLayout
from depgraph.g5_neo4j import select_edges
from depgraph.shared.neo4j_store import EDGE_TYPES, batches, edge_row, load_edges_query, node_row
from depgraph.shared.schemas import edge_id


def e(etype, s, t, **attrs):
    return {
        "edge_id": edge_id(etype, s, t),
        "edge_type": etype,
        "source": s,
        "target": t,
        "cross_document": False,
        "directed": etype != "RELATED",
        "method": "m",
        "run_id": "r",
        "attrs": attrs,
    }


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


@pytest.fixture
def run_dir(tmp_path):
    write(
        tmp_path / "edges_structural.jsonl",
        [
            e("CONTAINS", "d", "d#a"),
            e(
                "REFERENCES",
                "d#a",
                "d#b",
                count=2,
                source_unit_ids=["x", "y"],
                dataset_edge_ids=["1", "2"],
                target_kind="section",
            ),
        ],
    )
    write(
        tmp_path / "edges_related.jsonl",
        [
            e("RELATED", "d#a", "d#b", cosine=0.95, rank_source=1, rank_target=7),
            e("RELATED", "d#a", "d#c", cosine=0.91, rank_source=None, rank_target=None),
            e("RELATED", "d#b", "d#c", cosine=0.80, rank_source=6, rank_target=9),
        ],
    )
    write(
        tmp_path / "edges_depends_within.jsonl",
        [e("DEPENDS", "d#b", "d#a", evidence_source="q1", evidence_target="q2", reason="r", llm_call_id="k")],
    )
    return tmp_path  # no edges_depends_cross.jsonl: a missing file is allowed


def test_select_edges_filters_related_by_load_criterion(run_dir):
    got = select_edges(RunLayout(run_dir), "top_k:5", [0.90], [5, 10])
    assert [(x["source"], x["target"]) for x in got["RELATED"]] == [("d#a", "d#b")]
    assert len(got["CONTAINS"]) == len(got["REFERENCES"]) == len(got["DEPENDS"]) == 1
    assert {x["target"] for x in select_edges(RunLayout(run_dir), "cosine:0.90", [0.90], [5])["RELATED"]} == {
        "d#b",
        "d#c",
    }
    assert select_edges(RunLayout(run_dir), None, [0.90], [5])["RELATED"] == []


def test_unknown_load_criterion_stops(run_dir):
    with pytest.raises(SetupError):
        select_edges(RunLayout(run_dir), "cosine:0.5", [0.90], [5])


def test_rows_are_flat_neo4j_properties():
    r = edge_row(e("REFERENCES", "a", "b", count=2, source_unit_ids=["x"], nested={"no": 1}))
    assert r["props"]["count"] == 2 and r["props"]["source_unit_ids"] == ["x"]
    assert "nested" not in r["props"] and r["props"]["run_id"] == "r" and r["props"]["edge_type"] == "REFERENCES"
    n = node_row({"node_id": "a", "node_type": "Section", "heading_path": ["P", "S"], "run_id": "r", "order": 3})
    assert n["props"]["heading_path"] == ["P", "S"] and n["props"]["run_id"] == "r"


def test_batches_and_query_types():
    assert [len(b) for b in batches(list(range(1200)), 500)] == [500, 500, 200]
    for t in EDGE_TYPES:
        assert f"[e:{t}]" in load_edges_query(t) and "$run_id" in load_edges_query(t)
    with pytest.raises(ValueError):  # an explicit check, so it also holds under python -O
        load_edges_query("DROP")


def test_select_edges_reads_passage_edges_with_contains(run_dir):
    write(
        run_dir / "edges_passage.jsonl",
        [e("CONTAINS", "d#a", "d#a#psg1"), e("CONTAINS", "d#a", "d#a#psg2"), e("NEXT_PASSAGE", "d#a#psg1", "d#a#psg2")],
    )
    got = select_edges(RunLayout(run_dir), None, [0.90], [5])
    assert {x["target"] for x in got["CONTAINS"]} == {"d#a", "d#a#psg1", "d#a#psg2"}
    assert [(x["source"], x["target"]) for x in got["NEXT_PASSAGE"]] == [("d#a#psg1", "d#a#psg2")]


def test_select_edges_without_passage_file(run_dir):
    got = select_edges(RunLayout(run_dir), None, [0.90], [5])
    assert got["NEXT_PASSAGE"] == [] and len(got["CONTAINS"]) == 1


def test_select_edges_reads_version_edges(run_dir):
    write(
        run_dir / "edges_version.jsonl",
        [e("HAS_VERSION", "d", "d@v0001"), e("HAS_VERSION", "d", "d@v0002"), e("SUPERSEDES", "d@v0002", "d@v0001")],
    )
    got = select_edges(RunLayout(run_dir), None, [0.90], [5])
    assert len(got["HAS_VERSION"]) == 2 and [(x["source"], x["target"]) for x in got["SUPERSEDES"]] == [
        ("d@v0002", "d@v0001")
    ]
    assert len(got["CONTAINS"]) == 1  # version edges never count as CONTAINS

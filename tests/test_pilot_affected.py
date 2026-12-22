"""experiments/impact/pilot.py: the walk from an upload's changed sections over hand-made edge files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from depgraph.core.layout import RunLayout
from impact.pilot import affected_units, doc_id_of, load_pilot


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _edge(kind: str, a: str, b: str) -> dict:
    return {"edge_type": kind, "source": a, "target": b}


@pytest.fixture
def layout(tmp_path: Path) -> RunLayout:
    lay = RunLayout(tmp_path / "run")
    ids = ["x.md#s", "x.md#t", "a.md#1", "b.md#1", "c.md#1", "d.md#1", "e.md#1"]
    _write(lay.nodes, [{"node_id": i, "node_type": "Section", "doc_id": i.split("#")[0]} for i in ids])
    _write(
        lay.edges_structural,
        [
            _edge("REFERENCES", "a.md#1", "x.md#s"),
            _edge("REFERENCES", "x.md#s", "c.md#1"),
            _edge("CONTAINS", "x.md", "x.md#s"),
        ],
    )
    _write(lay.edges_related, [_edge("RELATED", "b.md#1", "a.md#1"), _edge("RELATED", "x.md#t", "x.md#s")])
    return lay


def _always(_attrs: dict) -> bool:
    return True


def test_walks_in_the_dependents_direction_with_decay(layout: RunLayout) -> None:
    got, used = affected_units(
        ["x.md#s"], layout, _always, ("REFERENCES", "RELATED"), depth=2, decay=0.5, dest_doc="x.md"
    )
    # a links to the changed section (1 edge); b is related to a (2 edges); c is only linked FROM x: not affected;
    # x.md#t is on the uploaded page itself
    assert got == [("a.md#1", 0.5), ("b.md#1", 0.25)]
    assert used == {"edges": {"REFERENCES": 2, "RELATED": 2}, "depends_file": None}


def test_depth_edge_types_and_pages_are_respected(layout: RunLayout) -> None:
    assert affected_units(["x.md#s"], layout, _always, ("REFERENCES",), depth=1)[0] == [("a.md#1", 0.5)]
    assert affected_units(["x.md#s"], layout, _always, ("RELATED",), depth=1, dest_doc="x.md")[0] == []
    got, _ = affected_units(["x.md#s"], layout, _always, depth=2, pages={"b.md"}, dest_doc="x.md")
    assert got == [("b.md#1", 0.25)]  # reached through a.md, which is outside the pilot pages
    with pytest.raises(ValueError, match="unknown edge types"):
        affected_units(["x.md#s"], layout, _always, ("CONTAINS",))


def test_depends_only_from_the_given_file(layout: RunLayout, tmp_path: Path) -> None:
    _write(layout.edges_depends_cross, [_edge("DEPENDS", "e.md#1", "x.md#s")])  # the run's own file: not used
    assert affected_units(["x.md#s"], layout, _always, ("DEPENDS",))[0] == []
    edges = tmp_path / "g4.jsonl"
    _write(edges, [_edge("DEPENDS", "d.md#1", "x.md#s")])
    got, used = affected_units(["x.md#s"], layout, _always, ("DEPENDS",), depends_file=edges)
    assert got == [("d.md#1", 0.5)]
    assert used["depends_file"]["rows"] == 1 and used["depends_file"]["partial"] is False
    judged = tmp_path / "judgements.jsonl"
    _write(judged, [{"source": "d.md#1", "target": "x.md#s", "outcome": "edge"},
                    {"source": "e.md#1", "target": "x.md#s", "outcome": "no"}])  # fmt: skip
    assert affected_units(["x.md#s"], layout, _always, ("DEPENDS",), depends_file=judged)[0] == [("d.md#1", 0.5)]


def test_load_pilot_reads_pages_events_and_expected(tmp_path: Path) -> None:
    pilot, incoming = tmp_path / "pilot", tmp_path / "incoming"
    pilot.mkdir()
    (pilot / "pilot_pages_2.txt").write_text("# note\ncontent/en/docs/a.md\ncontent/en/docs/b.md\n", encoding="utf-8")
    rows = [
        {"event_id": f"e{i}", "split": s, "folder": f"new_knowledge/synthetic/e{i}"}
        for i, s in ((2, "test"), (1, "dev"))
    ]
    _write(pilot / "pilot_events.jsonl", rows)
    for r in rows:
        folder = incoming / r["folder"]
        folder.mkdir(parents=True)
        (folder / "expected.json").write_text(json.dumps({"event_id": r["event_id"]}), encoding="utf-8")
    pages, events = load_pilot(pilot, incoming, "dev")
    assert pages == {"content/en/docs/a.md", "content/en/docs/b.md"}
    assert [e["event_id"] for e in events] == ["e1"] and events[0]["expected"] == {"event_id": "e1"}
    assert events[0]["document"] == incoming / "new_knowledge/synthetic/e1/document.md"
    assert [e["event_id"] for e in load_pilot(pilot, incoming, None)[1]] == ["e1", "e2"]
    assert doc_id_of("kubernetes/docs/a/b.md") == "content/en/docs/a/b.md"

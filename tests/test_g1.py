"""Unit tests for G1: lifting REFERENCES to sections, removing masked links, merging, scope split."""

from __future__ import annotations

import pytest

from depgraph.core.hashing import sha256_text
from depgraph.core.schemas import Edge, edge_id
from depgraph.pipeline.g1_structural import build_structural, page_section, to_section, validate_graph

A, B, C = "docs/a.md", "docs/b.md", "other/c.md"
KEEP = "an [unmasked link](/docs/c/) stays"
MASK = {
    "edge_id": "masked",
    "source_unit_id": A + "#x/y#l1",
    "ancestor_unit_ids": [A + "#x/y", A + "#x", A],
    "raw_link": "/docs/b/#second",
    "rendered_href": "/docs/b/#second",
    "anchor_text": "page b",
}


def unit(uid, doc, utype, parent, order, text="text"):
    return {
        "unit_id": uid,
        "doc_id": doc,
        "unit_type": utype,
        "parent_id": parent,
        "order": order,
        "heading_path": [uid],
        "text": text,
        "content_hash": "h",
        "n_tokens": len(text.split()),
    }


def corpus():
    us = [
        unit(A, A, "document", None, 0, text=f"A\n\n- see [page b](/docs/b/#second)\n\n{KEEP}"),
        unit(A + "#_intro", A, "section", A, 1),
        unit(A + "#_intro#p1", A, "paragraph", A + "#_intro", 2),
        unit(A + "#x", A, "section", A, 3),
        unit(A + "#x/y", A, "section", A + "#x", 4, text=f"Y\n\n- see [page b](/docs/b/#second)\n\n{KEEP}"),
        unit(A + "#x/y#l1", A, "list", A + "#x/y", 5, text="- see [page b](/docs/b/#second)"),
        unit(A + "#x/y#p2", A, "paragraph", A + "#x/y", 6),
        # B has no _intro section: a page link falls back to its first section by order
        unit(B, B, "document", None, 0),
        unit(B + "#second", B, "section", B, 2),
        unit(B + "#first", B, "section", B, 1),
        unit(B + "#first#p1", B, "paragraph", B + "#first", 3),
        unit(C, C, "document", None, 0),
        unit(C + "#_intro", C, "section", C, 1),
    ]
    return {u["unit_id"]: u for u in us}


def contains(s, t):
    return {"edge_id": f"c:{s}>{t}", "edge_type": "CONTAINS", "source": s, "target": t, "cross_document": False}


def ref(eid, s, t):
    return {"edge_id": eid, "edge_type": "REFERENCES", "source": s, "target": t, "cross_document": None}


def dataset_edges():
    return [
        contains(A, A + "#_intro"),
        contains(A + "#_intro", A + "#_intro#p1"),
        contains(A, A + "#x"),
        contains(A + "#x", A + "#x/y"),
        contains(A + "#x/y", A + "#x/y#l1"),
        contains(A + "#x/y", A + "#x/y#p2"),
        contains(B, B + "#first"),
        contains(B, B + "#second"),
        contains(B + "#first", B + "#first#p1"),
        contains(C, C + "#_intro"),
        ref("r1", A + "#x/y#l1", B),  # page link, B has no _intro -> B#first
        ref("r2", A + "#x/y#p2", B),  # same lifted pair -> merged, count 2
        ref("r3", A + "#x/y#p2", A),  # page link within doc -> A#_intro
        ref("r4", A + "#_intro#p1", B + "#second"),  # section target kept as is
        ref("r5", A + "#x/y#l1", C),  # target doc out of scope
        ref("r6", A + "#_intro#p1", A + "#_intro"),  # self-loop after lifting
        ref("masked", A + "#x/y#l1", B + "#second"),  # in link_masks -> removed before lifting
        ref("r7", B + "#first#p1", A + "#x/y"),
    ]


def build(scope=(A, B)):
    return build_structural(
        corpus(), dataset_edges(), [MASK], list(scope), "test-run", needs_truncation=lambda text: False
    )


def by_pair(res, etype="REFERENCES"):
    return {(e.source, e.target): e for e in res.edges if e.edge_type == etype}


def test_lift_block_to_enclosing_section():
    u = corpus()
    sec = {B: [u[B + "#first"], u[B + "#second"]]}
    assert to_section(u, A + "#x/y#l1", sec) == A + "#x/y"
    assert to_section(u, A + "#x/y", sec) == A + "#x/y"


def test_page_link_maps_to_intro_or_first_section():
    u = corpus()
    sections = {A: [u[A + "#_intro"], u[A + "#x"]], B: [u[B + "#second"], u[B + "#first"]]}
    assert page_section(A, sections) == A + "#_intro"
    assert page_section(B, sections) == B + "#first"


def test_references_merged_with_count_and_sources():
    e = by_pair(build())[(A + "#x/y", B + "#first")]
    assert e.attrs["count"] == 2
    assert e.attrs["source_unit_ids"] == [A + "#x/y#l1", A + "#x/y#p2"]
    assert e.attrs["dataset_edge_ids"] == ["r1", "r2"]
    assert e.attrs["target_kind"] == "document"
    assert e.cross_document is True
    assert e.edge_id == edge_id("REFERENCES", A + "#x/y", B + "#first")


def test_within_document_page_link_and_section_target():
    pairs = by_pair(build())
    assert pairs[(A + "#x/y", A + "#_intro")].cross_document is False
    assert pairs[(A + "#_intro", B + "#second")].attrs["target_kind"] == "section"
    assert (B + "#first", A + "#x/y") in pairs


def test_masked_link_removed_before_lifting():
    res = build()
    assert res.counts["references_masked_removed"] == 1
    assert all("masked" not in e.attrs.get("dataset_edge_ids", []) for e in res.edges)
    # the masked link was the only A#x/y -> B#second link, so that edge must not exist
    assert (A + "#x/y", B + "#second") not in by_pair(res)


def test_masked_link_removed_from_text_of_source_and_ancestors():
    res = build()
    nodes = {n.node_id: n for n in res.nodes}
    for nid in (A + "#x/y", A):
        assert "/docs/b/#second" not in nodes[nid].text
        assert "- see page b" in nodes[nid].text
        assert KEEP in nodes[nid].text
        assert nodes[nid].content_hash == sha256_text(nodes[nid].text)
    assert nodes[A + "#x"].text == "text" and nodes[A + "#x"].content_hash == "h"  # untouched ancestor
    assert res.counts["masks_applied"] == 1
    assert res.counts["masks_link_not_found"] == 0
    assert res.counts["nodes_text_masked"] == 2


def test_validate_graph_catches_masked_link_in_text():
    res = build_structural(corpus(), dataset_edges(), [], [A, B], "t", needs_truncation=lambda text: False)
    assert validate_graph(res.nodes, res.edges, [MASK])["masked_links_in_text"] == ["masked"]


def test_masks_out_of_scope_are_not_applied():
    res = build(scope=(B,))
    assert res.counts.get("masks_applied", 0) == 0


def test_out_of_scope_and_self_loop():
    res = build()
    assert [o.dataset_edge_id for o in res.out_of_scope] == ["r5"]
    assert res.out_of_scope[0].source_section == A + "#x/y"
    assert res.counts["references_self_loop_dropped"] == 1
    assert all(s != t for s, t in by_pair(res))


def test_contains_only_structural_and_tree():
    res = build()
    pairs = set(by_pair(res, "CONTAINS"))
    assert (A + "#x", A + "#x/y") in pairs
    assert all("#p" not in t and "#l" not in t for _, t in pairs)
    assert not any(validate_graph(res.nodes, res.edges, [MASK]).values())


def test_scope_limits_nodes():
    res = build(scope=(A,))
    assert {n.doc_id for n in res.nodes} == {A}
    # B is now out of scope, so links to B leave the graph
    assert {o.dataset_edge_id for o in res.out_of_scope} == {"r1", "r2", "r4", "r5"}


def test_edge_id_must_match_type_source_target():
    with pytest.raises(ValueError):
        Edge(
            edge_id="wrong",
            edge_type="CONTAINS",
            source="a",
            target="b",
            cross_document=False,
            method="dataset",
            run_id="r",
        )

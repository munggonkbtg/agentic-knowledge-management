"""Unit tests for G1: lifting REFERENCES to sections, removing masked links, merging, scope split."""

from __future__ import annotations

import re

import pytest

from depgraph.core.config import PassageConfig
from depgraph.core.files import sha256_text
from depgraph.graph.schemas import Edge, edge_id
from depgraph.pipeline.g1_structural import (
    build_passage_layer,
    build_structural,
    page_section,
    to_section,
    validate_graph,
    validate_passages,
)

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


def words(text: str) -> int:
    return len(text.split())


def word_offsets(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


NO_LIMIT = (words, words, 10**6)  # count_tokens, count_embed, max_tokens for build_structural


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
    return build_structural(corpus(), dataset_edges(), [MASK], list(scope), "test-run", *NO_LIMIT)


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


def test_unmasked_sibling_link_to_the_masked_url_is_dropped_too():
    """A sibling block in the masked link's section links the same URL: its Section text loses the link, so the
    held-out pair A#x/y -> B#second must not come back through the sibling's dataset edge."""
    sib = {**ref("sib", A + "#x/y#p2", B + "#second"), "evidence": {"raw_link": MASK["raw_link"]}}
    other = {**ref("other", A + "#_intro#p1", B + "#second"), "evidence": {"raw_link": MASK["raw_link"]}}
    res = build_structural(corpus(), [*dataset_edges(), sib, other], [MASK], [A, B], "r", *NO_LIMIT)
    assert res.counts["references_masked_sibling_removed"] == 1
    assert (A + "#x/y", B + "#second") not in by_pair(res)
    # a section that is not an ancestor of the masked link keeps its own link to the same URL
    assert "other" in by_pair(res)[(A + "#_intro", B + "#second")].attrs["dataset_edge_ids"]


def test_masked_link_removed_from_text_of_source_and_ancestors():
    res = build()
    nodes = {n.node_id: n for n in res.nodes}
    sec = nodes[A + "#x/y"]
    assert sec.text is not None
    assert "/docs/b/#second" not in sec.text and "- see page b" in sec.text and KEEP in sec.text
    assert sec.content_hash == sha256_text(sec.text)
    # the Document keeps no text (decision 73), but its hash is that of the masked page, so it changed too
    doc = nodes[A]
    assert doc.text is None
    assert doc.content_hash == sha256_text(f"A\n\n- see page b\n\n{KEEP}")
    assert nodes[A + "#x"].text == "text" and nodes[A + "#x"].content_hash == "h"  # untouched ancestor
    assert res.counts["masks_applied"] == 1
    assert res.counts["masks_link_not_found"] == 0
    assert res.counts["nodes_text_masked"] == 2


def test_validate_graph_catches_masked_link_in_text():
    res = build_structural(corpus(), dataset_edges(), [], [A, B], "t", *NO_LIMIT)
    assert validate_graph(corpus(), res.nodes, res.edges, [MASK])["masked_links_in_text"] == ["masked"]
    # a holdout row without the optional ancestor_unit_ids is still checked on the source's ancestor sections
    bare = {k: v for k, v in MASK.items() if k != "ancestor_unit_ids"}
    assert validate_graph(corpus(), res.nodes, res.edges, [bare])["masked_links_in_text"] == ["masked"]


def test_validate_graph_catches_a_mask_whose_link_form_is_not_matched():
    """A link form remove_link cannot match keeps the held-out URL in the text; G1 must stop, not count it."""
    units = corpus()
    units[A + "#x/y#l1"] = {**units[A + "#x/y#l1"], "text": "- see [page b](/docs/b/#second 'B')"}
    res = build_structural(units, dataset_edges(), [MASK], [A, B], "t", *NO_LIMIT)
    assert res.counts["masks_link_not_found"] == 1
    assert validate_graph(units, res.nodes, res.edges, [MASK])["masked_links_not_matched"] == ["masked"]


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
    assert not any(validate_graph(corpus(), res.nodes, res.edges, [MASK]).values())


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


# ---------------------------------------------------------------- Passage layer (docs/passage_plan.md)

D = "docs/d.md"
PMASK = {"edge_id": "pm", "source_unit_id": D + "#s#l1", "ancestor_unit_ids": [D + "#s", D], "raw_link": "/x/"}


def passage_corpus():
    us = [
        unit(D, D, "document", None, 0, text="intro para\n\n## S\n\n- see [b](/x/)\n\nmore words here"),
        unit(D + "#_intro", D, "section", D, 1, text="intro para"),
        unit(D + "#_intro#p1", D, "paragraph", D + "#_intro", 2, text="intro para"),
        unit(D + "#s", D, "section", D, 3, text="## S\n\n- see [b](/x/)\n\nmore words here"),
        unit(D + "#s#l1", D, "list", D + "#s", 4, text="- see [b](/x/)"),
        unit(D + "#s#p2", D, "paragraph", D + "#s", 5, text="more words here"),
        unit(D + "#empty", D, "section", D, 6, text="## Empty"),
    ]
    for u in us:
        u["heading_level"] = 0 if u["unit_id"].endswith("_intro") else 2
    return {u["unit_id"]: u for u in us}


def passage_layer(target=256, units=None):
    units = units or passage_corpus()
    edges = [contains(D, D + "#_intro"), contains(D, D + "#s"), contains(D, D + "#empty")]
    res = build_structural(units, edges, [PMASK], [D], "r", *NO_LIMIT)
    cfg = PassageConfig(target_tokens=target, max_tokens=max(target, 8), min_tokens=0, heading_prefix=False)
    passages, p_edges = build_passage_layer(
        units, res.nodes, [PMASK], words, words, word_offsets, cfg, max(target, 8), "r"
    )
    return units, res.nodes, passages, p_edges


def test_passages_built_from_masked_blocks_and_checks_pass():
    units, nodes, passages, p_edges = passage_layer()
    by_id = {p.node_id: p for p in passages}
    assert sorted(by_id) == [D + "#_intro#psg1", D + "#s#psg1"]  # no passage for a section without blocks
    assert by_id[D + "#s#psg1"].text == "- see b\n\nmore words here"  # masked link -> anchor text
    assert by_id[D + "#s#psg1"].unit_ids == [D + "#s#l1", D + "#s#p2"]
    assert all(e.edge_type == "CONTAINS" for e in p_edges)
    checks = validate_passages(units, nodes, passages, p_edges, [PMASK], 256)
    assert not any(checks.values()), checks


def test_next_passage_chain_within_section():
    units, nodes, passages, p_edges = passage_layer(target=3)
    s_passages = [p for p in passages if p.parent_id == D + "#s"]
    assert len(s_passages) == 2
    nxt = [(e.source, e.target) for e in p_edges if e.edge_type == "NEXT_PASSAGE"]
    assert nxt == [(D + "#s#psg1", D + "#s#psg2")]
    assert not any(validate_passages(units, nodes, passages, p_edges, [PMASK], 8).values())


def test_validate_passages_catches_broken_layer():
    units, nodes, passages, p_edges = passage_layer(target=3)
    no_next = [e for e in p_edges if e.edge_type != "NEXT_PASSAGE"]
    assert validate_passages(units, nodes, passages, no_next, [PMASK], 8)["next_passage_not_one_chain_per_section"]
    no_contains = [e for e in p_edges if not (e.edge_type == "CONTAINS" and e.target.endswith("#s#psg2"))]
    checks = validate_passages(units, nodes, passages, no_contains, [PMASK], 8)
    assert checks["passages_without_one_section_parent"] == [D + "#s#psg2"]
    dropped = [p for p in passages if p.node_id != D + "#s#psg2"]
    checks = validate_passages(units, nodes, dropped, p_edges, [PMASK], 8)
    assert checks["blocks_not_in_one_passage"] and checks["sections_text_not_covered_by_passages"] == [D + "#s"]
    assert validate_passages(units, nodes, passages, p_edges, [PMASK], 2)["passages_over_max_tokens"]
    leaked = [p.model_copy(update={"text": "- see [b](/x/)"}) if p.node_id == D + "#s#psg1" else p for p in passages]
    assert validate_passages(units, nodes, leaked, p_edges, [PMASK], 8)["masked_links_in_passage_text"] == ["pm"]


def test_sibling_block_linking_the_masked_url_loses_the_link_too():
    """The Section text loses every copy of a masked URL, so a sibling block's passage must lose it as well."""
    units = passage_corpus()
    units[D + "#s"]["text"] = "## S\n\n- see [b](/x/)\n\nmore [again](/x/) here"
    units[D + "#s#p2"]["text"] = "more [again](/x/) here"
    units, nodes, passages, p_edges = passage_layer(target=3, units=units)
    assert [p.text for p in passages if p.parent_id == D + "#s"] == ["- see b", "more again here"]
    assert not any(validate_passages(units, nodes, passages, p_edges, [PMASK], 8).values())
    leaked = [
        p.model_copy(update={"text": "more [again](/x/) here"}) if p.node_id == D + "#s#psg2" else p for p in passages
    ]
    assert validate_passages(units, nodes, leaked, p_edges, [PMASK], 8)["masked_links_in_passage_text"] == ["pm"]


def test_blockless_intro_with_page_title_text_has_no_passage():
    """An `_index.md` page with no body: ingest gives its _intro section the page title as text, and no blocks."""
    units = passage_corpus()
    units[D + "#_intro"]["text"] = "Page Title"
    del units[D + "#_intro#p1"]
    units, nodes, passages, p_edges = passage_layer(units=units)
    assert not [p for p in passages if p.parent_id == D + "#_intro"]
    assert not any(validate_passages(units, nodes, passages, p_edges, [PMASK], 256).values())
    stray = passages[0].model_copy(update={"node_id": D + "#_intro#psg1", "parent_id": D + "#_intro", "order": 1})
    checks = validate_passages(units, nodes, [*passages, stray], p_edges, [PMASK], 256)
    assert D + "#_intro" in checks["sections_text_not_covered_by_passages"]


def test_section_token_counts_and_truncation_at_the_limit():
    """n_tokens: the masked text alone; n_tokens_embed: what the model sees (here +1 for a fake prefix); a Section is
    flagged only above max_tokens; a Document has no n_tokens_embed (decision 86)."""
    embed = lambda t: words(t) + 1  # noqa: E731
    sec = corpus()[A + "#_intro"]  # "text": 1 word, so n_tokens_embed = 2
    for limit, flagged in ((1, True), (2, False), (3, False)):
        nodes = {
            n.node_id: n for n in build_structural(corpus(), dataset_edges(), [], [A], "r", words, embed, limit).nodes
        }
        n = nodes[sec["unit_id"]]
        assert (n.n_tokens, n.n_tokens_embed, n.truncated_for_embedding) == (1, 2, flagged), limit
        assert nodes[A].n_tokens_embed is None and not nodes[A].truncated_for_embedding

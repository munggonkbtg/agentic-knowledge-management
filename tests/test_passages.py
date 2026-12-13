"""Unit tests for the Passage chunker (shared/passages.py, docs/passage_plan.md). Tokens are counted as words."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import pytest

from depgraph.core.config import PassageConfig
from depgraph.shared.passages import (
    PASSAGE_VERSION,
    build_passages,
    coverage_ok,
    embed_input,
    passage_edges,
    section_body,
)

GOLDEN = Path(__file__).parent / "fixtures" / "golden" / "k8s" / "units.jsonl"
SEC = {"node_id": "d.md#s", "doc_id": "d.md", "heading_path": ["Doc", "S"]}


def words(text: str) -> int:
    return len(text.split())


def block(k: int, utype: str, text: str) -> dict:
    return {"unit_id": f"d.md#s#b{k}", "unit_type": utype, "text": text, "order": k}


def para(k: int, n: int, end: str = ".") -> dict:
    return block(k, "paragraph", " ".join(f"w{k}_{i}" for i in range(n)) + end)


def run(blocks, target=20, max_tokens=30, min_tokens=0, heading_prefix=False):
    cfg = PassageConfig(
        target_tokens=target, max_tokens=max_tokens, min_tokens=min_tokens, heading_prefix=heading_prefix
    )
    return build_passages(SEC, blocks, words, words, cfg, max_tokens, "r")


def test_short_section_gives_one_passage_and_empty_section_none():
    ps = run([para(1, 3), para(2, 3)])
    assert [p.node_id for p in ps] == ["d.md#s#psg1"]
    assert ps[0].unit_ids == ["d.md#s#b1", "d.md#s#b2"] and not ps[0].split_block
    assert ps[0].passage_version == PASSAGE_VERSION and ps[0].parent_id == "d.md#s"
    assert run([]) == []


def test_greedy_packing_respects_target_and_order():
    ps = run([para(1, 8), para(2, 8), para(3, 8), para(4, 8)], target=20)
    assert [p.unit_ids for p in ps] == [["d.md#s#b1", "d.md#s#b2"], ["d.md#s#b3", "d.md#s#b4"]]
    assert [p.order for p in ps] == [1, 2]
    # blocks are taken by `order`, not by list position
    assert run([para(2, 3), para(1, 3)])[0].unit_ids == ["d.md#s#b1", "d.md#s#b2"]


def test_no_passage_exceeds_max_tokens():
    ps = run([para(1, 25), block(2, "list", "\n".join(f"- item {i} a b c d e f" for i in range(20)))], max_tokens=30)
    assert all(p.n_tokens_embed <= 30 for p in ps)


def test_lead_in_paragraph_stays_with_next_block():
    lead = block(2, "paragraph", "Here is an example:")
    code = block(3, "code_block", "```\n" + "x " * 10 + "\n```")
    ps = run([para(1, 12), lead, code], target=20)
    assert [p.unit_ids for p in ps] == [["d.md#s#b1"], ["d.md#s#b2", "d.md#s#b3"]]


def test_large_blocks_split_by_kind():
    items = [f"{i}. step {i} " + "x " * 6 + "\n   more text" for i in range(1, 8)]
    lst = block(1, "list", "\n".join(items))
    ps = run([lst], target=20, max_tokens=30)
    assert len(ps) > 1 and all(p.split_block for p in ps)
    assert all(p.text.lstrip()[0].isdigit() for p in ps)  # every piece starts at a top-level item
    code = block(1, "code_block", "\n".join(f"line {i} a b c" for i in range(20)))
    cps = run([code], target=20, max_tokens=30)
    assert all(p.split_block and p.n_tokens_embed <= 30 for p in cps)
    long_par = block(1, "paragraph", " ".join(f"Sentence {i} has five words." for i in range(12)))
    pps = run([long_par], target=20, max_tokens=30)
    assert all(p.text.endswith(".") for p in pps)  # cut at sentence ends


def test_one_atom_over_the_cap_falls_back_to_words():
    ps = run([block(1, "paragraph", " ".join(["word"] * 70))], target=20, max_tokens=30)
    assert len(ps) >= 3 and all(p.n_tokens_embed <= 30 for p in ps)


def test_short_tail_is_merged():
    blocks = [para(1, 15), para(2, 15), para(3, 6)]
    assert len(run(blocks, target=20, max_tokens=40, min_tokens=0)) == 3
    merged = run(blocks, target=20, max_tokens=40, min_tokens=7)
    assert len(merged) == 2 and merged[-1].unit_ids == ["d.md#s#b2", "d.md#s#b3"]
    # not merged when the result would exceed max_tokens
    assert len(run(blocks, target=20, max_tokens=17, min_tokens=7)) == 3


def test_heading_prefix_counts_in_budget_but_not_in_text():
    ps = run([para(1, 8), para(2, 8)], target=20, heading_prefix=True)
    assert len(ps) == 1 and "Doc" not in ps[0].text
    assert ps[0].n_tokens_embed == words(embed_input(SEC["heading_path"], ps[0].text, True))
    assert ps[0].n_tokens_embed > ps[0].n_tokens
    assert len(run([para(1, 9), para(2, 9)], target=20, heading_prefix=True)) == 2


def test_deterministic():
    blocks = [
        para(1, 12),
        block(2, "paragraph", "See:"),
        block(3, "list", "\n".join(f"- i{i} a b c" for i in range(15))),
    ]
    a = [p.model_dump_json() for p in run(blocks)]
    b = [p.model_dump_json() for p in run(blocks)]
    assert a == b


def test_edges():
    ps = run([para(1, 15), para(2, 15), para(3, 15)])
    es = passage_edges(ps, "r")
    contains = [(e.source, e.target) for e in es if e.edge_type == "CONTAINS"]
    nxt = [(e.source, e.target) for e in es if e.edge_type == "NEXT_PASSAGE"]
    assert contains == [("d.md#s", p.node_id) for p in ps]
    assert nxt == [("d.md#s#psg1", "d.md#s#psg2"), ("d.md#s#psg2", "d.md#s#psg3")]
    assert all(e.method == PASSAGE_VERSION and not e.cross_document and not e.attrs for e in es)


def test_section_body():
    assert section_body("## Title\n\nbody", 2) == "\nbody"
    assert section_body("intro text", 0) == "intro text"
    assert section_body("## Title", 2) == ""
    assert section_body("Title\n=====\n\nbody", 1) == "\nbody"  # setext: the underline is part of the heading
    assert section_body("## Title\n---\n\nbody", 2) == "---\n\nbody"  # after an ATX heading, --- is a rule


def _golden_sections():
    units = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    kids = defaultdict(list)
    for u in units:
        if u["unit_type"] not in ("document", "section"):
            kids[u["parent_id"]].append(u)
    return [(u, kids[u["unit_id"]]) for u in units if u["unit_type"] == "section"]


@pytest.mark.parametrize("target", [32, 256])
def test_coverage_on_golden_fixture(target):
    sections = _golden_sections()
    assert sections
    for s, blocks in sections:
        sec = {"node_id": s["unit_id"], "doc_id": s["doc_id"], "heading_path": s["heading_path"]}
        cfg = PassageConfig(target_tokens=target, max_tokens=max(target, 64))
        ps = build_passages(sec, blocks, words, words, cfg, max(target, 64), "r")
        assert coverage_ok(s["text"], s["heading_level"], ps), s["unit_id"]
        assert all(p.n_tokens_embed <= max(target, 64) for p in ps)
        assert bool(ps) == bool(blocks)


@pytest.mark.parametrize("dataset", ["mini-commonmark", "mini-hugo"])
def test_coverage_on_ingested_fixture_datasets(dataset):
    from depgraph.shared.ingest import build_corpus
    from depgraph.shared.ingest.dataset import open_source

    _, units, _, _ = build_corpus(open_source(Path(__file__).parent / "fixtures" / "datasets" / dataset), words)
    kids = defaultdict(list)
    for u in units:
        if u["unit_type"] not in ("document", "section"):
            kids[u["parent_id"]].append(u)
    sections = [u for u in units if u["unit_type"] == "section"]
    assert sections
    for s in sections:
        sec = {"node_id": s["unit_id"], "doc_id": s["doc_id"], "heading_path": s["heading_path"]}
        ps = build_passages(
            sec, kids[s["unit_id"]], words, words, PassageConfig(target_tokens=8, max_tokens=16), 16, "r"
        )
        assert coverage_ok(s["text"], s["heading_level"], ps), s["unit_id"]


def test_coverage_accepts_a_block_repeating_the_heading_line():
    """Ingest can repeat the heading as a paragraph block (an HTML comment right above it, K8s `<!-- overview -->`)."""
    text = "## Model\n\nBody words."
    ps = run([block(1, "paragraph", "## Model"), block(2, "paragraph", "Body words.")])
    assert coverage_ok(text, 2, ps, first_block="## Model")
    # without that first block, a heading inside the passages is an error (text never holds the heading)
    assert not coverage_ok(text, 2, ps)
    assert not coverage_ok(text, 2, ps, first_block="Body words.")


def test_split_pieces_rejoin_with_their_own_separator():
    """Pieces of one split block that end up in one passage (here by the short-tail merge) keep the block's own
    separator, so a table stays one table."""
    rows = "\n".join(f"x{i} y" for i in range(11))  # 22 words, over max 20
    ps = run([block(1, "table", rows)], target=10, max_tokens=20, min_tokens=3)
    assert len(ps) == 2 and all(p.split_block for p in ps)
    assert "\n\n" not in ps[1].text and ps[1].text.count("\n") == 5
    assert "\n".join(p.text for p in ps) == rows


def test_short_tail_measured_on_its_own_text():
    """min_tokens counts the tail's own text, not the model prefix and special tokens every passage carries."""
    from depgraph.shared.passages import pack_section

    def with_overhead(text: str) -> int:  # like e5: "passage: " prefix plus special tokens
        return words(text) + 5

    blocks = [para(1, 14), para(2, 3)]  # 19 and 8 tokens with overhead; 22 together, over target 20
    cfg = PassageConfig(target_tokens=20, max_tokens=40, min_tokens=4, heading_prefix=False)
    assert len(pack_section(["S"], blocks, with_overhead, cfg, 40)) == 1  # tail text 3 < 4: merged
    cfg3 = cfg.model_copy(update={"min_tokens": 3})
    assert len(pack_section(["S"], blocks, with_overhead, cfg3, 40)) == 2  # 3 is not under 3: kept apart

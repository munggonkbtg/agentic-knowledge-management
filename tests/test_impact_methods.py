"""experiments/impact: embedding query pieces and scores, RRF, graph expansion (directions, seeds, decay), edge loading,
memo and report, on hand-made data. Fake vectors only: no model, no Neo4j."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from depgraph.core.layout import RunLayout
from depgraph.graph.related import criteria
from impact.embedding import EmbeddingScores, encode_queries, fit, heading_parts, split_query
from impact.fusion import rrf, rrf_method
from impact.graph import (
    LEDGER_PRESETS,
    dest_graph_method,
    graph_method,
    impact_adjacency,
    ledger_method,
    ledger_scores,
    load_edges,
    normalise,
    propagate,
    shuffled_edges,
)
from impact.harness import KS, memo, summarise_groups
from impact.report import render, sign_flip_p, strongest_baseline


def words(text: str) -> int:
    return len(text.split())


def chars(text: str) -> list[tuple[int, int]]:  # one token per character
    return [(i, i + 1) for i in range(len(text))]


# ---------------------------------------------------------------- embed


def test_heading_parts_ignore_headings_in_code_fences() -> None:
    text = "intro\n# A\none\n```\n# not a heading\n```\n## B\ntwo\n"
    assert heading_parts(text) == ["intro", "# A\none\n```\n# not a heading\n```", "## B\ntwo"]
    assert heading_parts("# only\n") == ["# only"]
    assert heading_parts("  \n") == []


def test_fit_cuts_at_the_coarsest_separator_and_packs() -> None:
    assert fit("a b c", words, 5, chars) == ["a b c"]
    assert fit("a b\n\nc d\n\ne f", words, 4, chars) == ["a b\n\nc d", "e f"]
    assert fit("a b c d e", words, 2, chars) == ["a b", "c d", "e"]  # no paragraph or line: cut at spaces
    # no whitespace (a long Thai run, a URL): token windows within the budget, nothing lost, nothing truncated
    thai = "หน่วยที่เล็กที่สุด" * 3
    got = fit(thai, len, 7, chars)
    assert "".join(got) == thai and all(len(p) <= 7 for p in got) and len(got) > 1
    pieces = split_query("# H\n" + " ".join(["w"] * 9), words, 4, chars)
    assert all(words(p) <= 4 for p in pieces) and " ".join(pieces).split() == ["#", "H", *["w"] * 9]


def test_embedding_scores_take_the_best_piece_and_embed_once() -> None:
    vec = {"# A\nalpha": [1.0, 0.0], "# B\nbeta": [0.0, 1.0], "gamma": [1.0, 1.0]}
    calls: list[list[str]] = []

    def embed(texts: list[str]) -> np.ndarray:
        calls.append(texts)
        return np.array([vec[t] for t in texts])

    enc = encode_queries(["# A\nalpha\n# B\nbeta", "gamma", "gamma", ""], words, 50, embed, chars)
    assert len(calls) == 1 and sorted(calls[0]) == sorted(vec)
    assert enc["# A\nalpha\n# B\nbeta"].shape == (2, 2) and enc[""].shape[0] == 0
    assert np.allclose(np.linalg.norm(enc["gamma"], axis=1), 1.0)
    rows = {"s1": 0, "s2": 1, "s3": 2}
    matrix = np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]])
    method = EmbeddingScores(rows, matrix, enc)
    got = method("# A\nalpha\n# B\nbeta", ["s1", "s2", "s3", "unknown"])
    assert got == pytest.approx({"s1": 1.0, "s2": 1.0, "s3": 0.0})  # s3: best of -1 (A) and 0 (B)
    assert method("", ["s1"]) == {}
    with pytest.raises(KeyError):
        method("never encoded", ["s1"])


# ---------------------------------------------------------------- fusion and memo


def test_rrf() -> None:
    got = rrf([["a", "b"], ["b", "c"]], k=1)
    assert got == pytest.approx({"a": 1 / 2, "b": 1 / 3 + 1 / 2, "c": 1 / 3})
    m1 = lambda q, c: {"a": 2.0, "b": 1.0}  # noqa: E731
    m2 = lambda q, c: {"b": 5.0, "zz": 9.0}  # noqa: E731  (zz is not a candidate: not ranked)
    assert rrf_method([m1, m2], k=1)("q", ["a", "b"]) == pytest.approx({"a": 1 / 2, "b": 1 / 3 + 1 / 2})


def test_memo_calls_the_method_once_per_query_and_candidates() -> None:
    calls = []

    def method(q: str, c: Any) -> dict[str, float]:
        calls.append(q)
        return {"a": 1.0}

    m = memo(method)
    assert m("q", ["a"]) == m("q", ("a",)) == {"a": 1.0}
    m("q", ["a", "b"])
    assert calls == ["q", "q"]


# ---------------------------------------------------------------- graph


def _edge(kind: str, a: str, b: str, **attrs: Any) -> dict[str, Any]:
    return {"edge_type": kind, "source": a, "target": b, "attrs": attrs}


def test_impact_adjacency_walks_references_and_depends_backwards_and_related_both_ways() -> None:
    edges = [
        _edge("REFERENCES", "linker", "page"),  # linker links to page: page changes -> linker
        _edge("DEPENDS", "user", "page"),  # user depends on page: page changes -> user
        _edge("RELATED", "page", "twin"),
        _edge("CONTAINS", "doc", "page"),
        _edge("REFERENCES", "page", "page"),
    ]
    adj = impact_adjacency(edges, ("REFERENCES", "DEPENDS", "RELATED"))
    assert adj["page"] == {"linker", "user", "twin"}
    assert adj["twin"] == {"page"}
    assert "linker" not in adj and "user" not in adj  # never forwards
    assert impact_adjacency(edges, ("REFERENCES",)) == {"page": frozenset({"linker"})}


def test_normalise() -> None:
    assert normalise({"a": 3.0, "b": 1.0}, ["a", "b", "c"]) == {"a": 1.0, "b": 1 / 3}  # c unscored = 0
    assert normalise({"a": 2.0, "b": 2.0}, ["a", "b"]) == {"a": 1.0, "b": 1.0}
    assert normalise({"x": 5.0}, []) == {}


def test_propagate_seeds_hops_decay_and_own_score() -> None:
    adj = {"s1": frozenset({"n1"}), "n1": frozenset({"n2"}), "s2": frozenset({"n1", "low"})}
    base = {"s1": 4.0, "s2": 2.0, "low": 1.0}
    cands = ["s1", "s2", "low", "n1", "n2", "z"]  # z: min, unscored
    one = propagate(base, cands, adj, seeds=1, hops=1, decay=0.5)
    assert one == pytest.approx({"s1": 1.0, "s2": 0.5, "low": 0.25, "n1": 0.5})  # only s1 seeds
    two = propagate(base, cands, adj, seeds=2, hops=2, decay=0.5)
    assert two["n1"] == pytest.approx(0.5)  # best path: from s1
    assert two["n2"] == pytest.approx(0.25)  # s1 -> n1 -> n2
    assert two["low"] == pytest.approx(0.25)  # own 0.25 vs 0.5 * 0.5 from s2: equal, kept
    assert propagate(base, cands, adj, seeds=2, hops=0, decay=0.5) == normalise(base, cands)
    method = graph_method(lambda q, c: base, adj, 1, 1, 0.5)
    assert method("q", cands) == one


def test_propagate_extra_seeds_and_sum() -> None:
    adj = {"dest#1": frozenset({"linker"}), "s1": frozenset({"n1"})}
    base = {"s1": 4.0, "linker": 1.0, "n1": 2.0}
    cands = ["s1", "linker", "n1", "z"]
    got = propagate(base, cands, adj, seeds=0, hops=1, decay=0.8, extra_seeds={"dest#1": 1.0})
    assert got == pytest.approx({"s1": 1.0, "linker": 0.8, "n1": 0.5})  # only dest seeds; linker raised
    summed = propagate(base, cands, adj, seeds=1, hops=1, decay=0.8, extra_seeds={"dest#1": 1.0}, combine="sum")
    assert summed == pytest.approx({"s1": 1.0, "linker": 0.25 + 0.8, "n1": 0.5 + 0.8})
    with pytest.raises(ValueError):
        propagate(base, cands, adj, 1, 1, 0.5, combine="mean")


def test_dest_seeds_are_the_sections_that_are_not_candidates() -> None:
    adj = impact_adjacency([_edge("REFERENCES", "other#a", "dest#1")], ("REFERENCES",))
    sections = ["dest#1", "dest#2", "other#a", "other#b"]
    base = lambda q, c: {"other#b": 1.0}  # noqa: E731
    method = dest_graph_method(base, adj, sections, seeds=0, hops=1, decay=0.5, weight=1.0, combine="max")
    assert method("q", ["other#a", "other#b"]) == {"other#b": 1.0, "other#a": 0.5}  # links to the replaced page
    assert method("q", sections) == {"other#b": 1.0}  # a new page: no destination sections, base unchanged


def test_ledger_orders_by_edge_kind_then_base_score() -> None:
    edges = [
        _edge("REFERENCES", "cites", "t"),  # cites links to target t
        _edge("DEPENDS", "needs", "t"),
        _edge("RELATED", "t", "twin"),
        _edge("RELATED", "both", "t"),
        _edge("REFERENCES", "both", "t"),  # two kinds: weights add
        _edge("REFERENCES", "t", "cited"),  # t links out: not impacted (upstream)
    ]
    adjs = {k: impact_adjacency(edges, (k,)) for k in ("REFERENCES", "DEPENDS", "RELATED")}
    base = {"t": 9.0, "twin": 8.0, "needs": 1.0, "cites": 0.0, "far": 5.0}
    cands = ["t", "cites", "needs", "twin", "both", "cited", "far"]
    got = ledger_scores(base, cands, adjs, seeds=1)
    order = sorted(got, key=lambda s: -got[s])
    assert order[:5] == ["t", "both", "cites", "needs", "twin"]  # target > REF+REL > REF > DEP > REL, base aside
    assert got["both"] == pytest.approx(60.0) and got["far"] == pytest.approx(5 / 9)
    assert "cited" not in got
    method = ledger_method(lambda q, c: base, adjs, cands, 1)
    assert method("q", cands) == got  # a new page: no destination sections


def test_ledger_targets_the_replaced_page_even_when_it_is_not_a_candidate() -> None:
    edges = [_edge("REFERENCES", "linker", "dest#1"), _edge("DEPENDS", "user", "dest#2")]
    adjs = {k: impact_adjacency(edges, (k,)) for k in ("REFERENCES", "DEPENDS", "RELATED")}
    base = lambda q, c: {"top": 5.0, "linker": 1.0}  # noqa: E731
    sections = ["dest#1", "dest#2", "top", "linker", "user"]
    got = ledger_method(base, adjs, sections, seeds=0)("q", ["top", "linker", "user"])
    assert got["linker"] == pytest.approx(50.2) and got["user"] == pytest.approx(30.0)
    assert got["top"] == pytest.approx(1.0)  # seeds 0: base only (linker 50 + its base 1/5)


def test_ledger_presets_keep_the_order_except_uniform() -> None:
    for name, w in LEDGER_PRESETS.items():
        levels = [w["target"], w["REFERENCES"], w["DEPENDS"], w["RELATED"]]
        if name == "uniform":
            assert len(set(levels)) == 1
        else:
            assert levels == sorted(levels, reverse=True) and len(set(levels)) == 4, name


def test_ledger_method_uses_the_preset_weights() -> None:
    edges = [_edge("REFERENCES", "cites", "t"), _edge("RELATED", "t", "twin")]
    adjs = {k: impact_adjacency(edges, (k,)) for k in ("REFERENCES", "DEPENDS", "RELATED")}
    base = {"t": 4.0, "twin": 2.0, "cites": 0.0}
    cands = ["t", "cites", "twin"]
    boost = ledger_method(lambda q, c: base, adjs, cands, 1, LEDGER_PRESETS["boost_ref"])("q", cands)
    assert boost["cites"] == pytest.approx(80.0)
    flat = ledger_method(lambda q, c: base, adjs, cands, 1, LEDGER_PRESETS["uniform"])("q", cands)
    assert flat["twin"] > flat["cites"]  # same kind weight (25): the base score breaks the tie
    assert flat["twin"] == pytest.approx(25.5) and flat["t"] == pytest.approx(26.0)


def test_load_edges_filters_related_and_skips_missing_depends(tmp_path: Path) -> None:
    lay = RunLayout(tmp_path)

    def write(path: Path, rows: list[dict[str, Any]]) -> None:
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    write(lay.edges_structural, [_edge("CONTAINS", "d", "a"), _edge("REFERENCES", "a", "b")])
    write(
        lay.edges_related,
        [
            _edge("RELATED", "a", "c", cosine=0.8, rank_source=3, rank_target=None),
            _edge("RELATED", "a", "d", cosine=0.8, rank_source=9, rank_target=None),
        ],
    )
    rule = criteria([0.95], [5])["top_k:5"]
    by_kind, info = load_edges(lay, rule)
    assert [e["target"] for e in by_kind["RELATED"]] == ["c"]
    assert info["edges"] == {"REFERENCES": 1, "RELATED": 1, "DEPENDS": 0}
    assert info["files"]["edges_depends_within.jsonl"] is None
    write(lay.edges_depends_cross, [_edge("DEPENDS", "x", "b")])
    assert len(load_edges(lay, rule)[0]["DEPENDS"]) == 1
    lay.edges_related.unlink()
    with pytest.raises(FileNotFoundError):
        load_edges(lay, rule)


# ---------------------------------------------------------------- report


def _row(method: str, event: str, recall: float) -> dict[str, Any]:
    r: dict[str, Any] = {
        "method": method,
        "query": "diff",
        "event_id": event,
        "source": "synthetic",
        "upload_as": "new_knowledge",
        "classification": "conflicting",
        "label_quality": "gold",
        "gold_sections": 2,
        "gold_docs": 1,
        "ranked": 5,
        "reciprocal_rank": recall,
        "rank_all_found": None,
        "top": ["x#1", "x#2", "x#3"],
        "gold_ranks": {"g#1": 1 if recall else None, "g#2": None},
        "fact": "A is B [B -> C]",
    }
    for k in KS:
        r |= {f"recall@{k}": recall, f"precision@{k}": recall / k, f"doc_recall@{k}": recall}
    return r


def test_report_lists_tables_and_the_worst_events() -> None:
    rows = [_row("bm25", "e1", 0.5), _row("bm25", "e2", 0.0), _row("bm25+RELATED/n10/h1/d0.5", "e1", 1.0)]
    summary = {
        f"{m}/diff": summarise_groups([r for r in rows if r["method"] == m])
        for m in ("bm25", "bm25+RELATED/n10/h1/d0.5")
    }
    report = {
        "split": "dev",
        "sections": 9,
        "events": 3,
        "scorable_events": 2,
        "events_with_a_diff_query": 1,
        "methods": {},
        "summary": summary,
    }
    text = render(report, rows, worst=1, query="diff")
    assert "| bm25/diff | 2 | 0.250 (" in text
    assert "### bm25 / diff" in text and "### bm25+RELATED/n10/h1/d0.5 / diff" in text
    worst = text.split("### bm25 / diff")[1].split("###")[0]
    assert "**e2**" in worst and "**e1**" not in worst  # worst=1: only the lowest recall
    assert "fact: A is B [B -> C]" in worst and "`g#1` (rank none)" in worst


def test_depends_file_replaces_the_runs_depends_files(tmp_path: Path) -> None:
    """Edge rows and judgement rows give the same edges; only outcome `edge` counts, and judgements are partial."""
    lay = RunLayout(tmp_path)
    rows = {
        lay.edges_structural: [],
        lay.edges_related: [],
        lay.edges_depends_cross: [_edge("DEPENDS", "ignored", "b")],
        tmp_path / "edges.jsonl": [_edge("DEPENDS", "a", "b")],
        tmp_path / "judged.jsonl": [
            {"source": "a", "target": "b", "outcome": "edge"},
            {"source": "b", "target": "a", "outcome": "no"},
            {"source": "c", "target": "a", "outcome": "yes_evidence_missing"},
        ],
    }
    for path, rs in rows.items():
        path.write_text("".join(json.dumps(r) + "\n" for r in rs), encoding="utf-8")
    for name, partial in (("edges.jsonl", False), ("judged.jsonl", True)):
        by_kind, info = load_edges(lay, lambda _: True, tmp_path / name)
        assert impact_adjacency(by_kind["DEPENDS"], ("DEPENDS",)) == {"b": frozenset({"a"})}
        assert info["depends_file"]["partial"] is partial and info["edges"]["DEPENDS"] == 1


def test_sign_flip_p() -> None:
    assert sign_flip_p([0.0] * 5, 13) == 1.0
    assert sign_flip_p([0.1, -0.1, 0.1, -0.1], 13) == 1.0
    assert abs(sign_flip_p([0.1] * 5, 13) - 2 / 32) < 0.01  # exact: only all + and all - reach the sum
    assert sign_flip_p([0.1] * 20, 13) < 0.001


def test_paired_table_uses_the_strongest_baseline_without_a_graph() -> None:
    def row(method: str, event: str, recall: float) -> dict[str, Any]:
        ks = {f"{m}@{k}": recall for m in ("recall", "doc_recall", "precision") for k in KS}
        extra = {"source": "s", "upload_as": "u", "classification": "c", "label_quality": None, "rank_all_found": None}
        extra |= {"gold_sections": 1, "gold_ranks": {}, "top": []}
        return {"method": method, "query": "diff", "event_id": event, "reciprocal_rank": recall, **ks, **extra}

    scores = {"bm25": (0.0, 0.5), "rrf": (0.5, 0.5), "rrf+graph": (1.0, 0.5)}
    rows = [row(m, e, v) for m, vs in scores.items() for e, v in zip(("e1", "e2"), vs, strict=True)]
    summary = {f"{m}/diff": summarise_groups([r for r in rows if r["method"] == m]) for m in scores}
    assert strongest_baseline(summary, "diff") == "rrf"  # not the graph method, though it scores higher
    report = {"split": "dev", "sections": 1, "events": 2, "scorable_events": 2, "events_with_a_diff_query": 0}
    text = render({**report, "seed": 7, "code_commit": "abc", "summary": summary}, rows, worst=1, query="diff")
    assert "| rrf+graph/diff | rrf | +0.250 (+0.000..+0.500), p=1.0000, 1 / 0 |" in text
    assert "- code_commit: `abc`" in text and "- seed: `7`" in text


# ---------------------------------------------------------------- CONTAINS, random-graph control, second-tier gold


def test_contains_is_walked_both_ways_only_when_named() -> None:
    edges = [_edge("CONTAINS", "parent", "child"), _edge("REFERENCES", "a", "parent")]
    assert impact_adjacency(edges, ("CONTAINS",)) == {"parent": frozenset({"child"}), "child": frozenset({"parent"})}
    assert "child" not in impact_adjacency(edges, ("REFERENCES", "RELATED", "DEPENDS"))


def test_shuffled_edges_keep_degrees_and_document_crossing() -> None:
    doc_of = {f"d{d}#s{i}": f"d{d}" for d in range(6) for i in range(5)}
    nodes = sorted(doc_of)
    edges = [_edge("REFERENCES", a, nodes[(i * 7 + 3) % len(nodes)]) for i, a in enumerate(nodes)]
    edges = [e for e in edges if e["source"] != e["target"]]
    got = shuffled_edges(edges, doc_of, 1)
    assert got == shuffled_edges(edges, doc_of, 1) and got != edges
    assert sorted(e["source"] for e in got) == sorted(e["source"] for e in edges)
    assert sorted(e["target"] for e in got) == sorted(e["target"] for e in edges)
    assert len({(e["source"], e["target"]) for e in got}) == len(edges)
    for old, new in zip(edges, got, strict=True):
        assert new["source"] != new["target"]
        assert (doc_of[new["source"]] == doc_of[new["target"]]) == (doc_of[old["source"]] == doc_of[old["target"]])


def test_second_tier_sections_take_the_strongest_agreed_label() -> None:
    from impact.second_tier_gold import T1, T2, tiers

    got = tiers(
        {
            "states": {T1, T2, "agreed_not_affected"},
            "depends": {T2, "disagreement_requires_review"},
            "open": {"agreed_not_affected", "mixed_role_requires_adjudication"},
            "clean": {"agreed_not_affected"},
        }
    )
    assert got == {"t1": {"states"}, "t2": {"depends"}, "unknown": {"open"}}


def test_within_document_targets_ppr_and_position() -> None:
    from impact.graph import both_ways, nearest_method, page_rest, ppr_method, random_method

    doc_of = {"p#t": "p", "p#a": "p", "p#b": "p", "q#x": "q"}
    dest_of = page_rest(doc_of)
    cands = ["p#a", "p#b"]
    assert set(dest_of(cands)) == {"p#t"}  # not q#x, which `sections - candidates` would add

    def base(_q: str, _c: Any) -> dict[str, float]:
        return {"p#a": 1.0, "p#b": 0.2}

    # p#b depends on p#t: a change of p#t reaches p#b. Without dest_of the other page's section is a target too.
    adjs = {"DEPENDS": impact_adjacency([_edge("DEPENDS", "p#b", "p#t"), _edge("DEPENDS", "p#a", "q#x")], ("DEPENDS",))}
    within = ledger_method(base, adjs, doc_of, 0, dest_of=dest_of)("q", cands)
    assert within["p#b"] > within["p#a"]
    cross = ledger_method(base, adjs, doc_of, 0)("q", cands)
    assert cross["p#a"] > cross["p#b"]
    # both ways: p#t depends on p#a is found from the target p#t too
    up = {"DEPENDS": both_ways(impact_adjacency([_edge("DEPENDS", "p#t", "p#a")], ("DEPENDS",)))}
    assert ledger_method(base, up, doc_of, 0, dest_of=dest_of)("q", cands)["p#a"] > 30

    # PageRank by hand: restart only at p#t, one edge p#t -> p#a, p#a has no edge out (restart).
    # p_t = (1 - d) + d * p_a and p_a = d * p_t  =>  p_a = d / (1 + d) = 1/3 for d = 0.5
    adj = {"p#t": frozenset({"p#a"})}
    got = ppr_method(lambda _q, _c: {}, adj, doc_of, 0, dest_of, damping=0.5)("q", cands)
    assert got == {"p#a": pytest.approx(1 / 3)}

    near = nearest_method({"p#t": 5, "p#a": 9, "p#b": 6, "q#x": 0}, dest_of)("q", cands)
    assert near["p#b"] > near["p#a"]
    rnd = random_method(1)
    assert rnd("q", cands) == rnd("q", cands) and set(rnd("q", cands)) == set(cands)


def test_graph_as_a_ranker_fused_by_rrf() -> None:
    from impact.bm25 import BM25
    from impact.graph import doc_rank_method, doc_weights, graph_rank_method, rm3_method

    doc_of = {"d#1": "d", "a#1": "a", "a#2": "a", "b#1": "b", "c#1": "c"}
    cands = ["a#1", "a#2", "b#1", "c#1"]  # d is the page being replaced

    def base(_q: str, _c: Any) -> dict[str, float]:
        return {"a#1": 1.0, "a#2": 0.5, "b#1": 0.2}

    # a#2 links to d#1, so a change of d#1 reaches a#2; c#1 is tied to a#2 (TERM, both ways)
    adj = impact_adjacency([_edge("REFERENCES", "a#2", "d#1"), _edge("TERM", "c#1", "a#2")], ("REFERENCES", "TERM"))
    got = graph_rank_method(base, adj, doc_of, 0, 2, 0.5)("q", cands)
    assert set(got) == {"a#2", "c#1"}  # the walk only: a#1, the base's best, is not ranked
    assert got["a#2"] == pytest.approx(0.5, abs=1e-5) and got["c#1"] == pytest.approx(0.25, abs=1e-5)
    # no edges: the graph ranks nothing, and the fusion is the fusion of the others
    nothing = graph_rank_method(base, {}, doc_of, 5, 2, 0.5)
    assert nothing("q", cands) == {}
    assert rrf_method([base, nothing])("q", cands) == rrf_method([base])("q", cands)
    # hand-computed RRF, k = 60: a#2 is 2nd in base and 1st in the graph
    fused = rrf_method([base, graph_rank_method(base, adj, doc_of, 0, 2, 0.5)])("q", cands)
    assert fused["a#2"] == pytest.approx(1 / 62 + 1 / 61) and fused["a#1"] == pytest.approx(1 / 61)

    # document edges: d was edited together with a (weight 0.5); b and c have no edge to d
    w = doc_weights([{"edge_type": "COCHANGE", "source": "d", "target": "a", "weight": 0.5}])
    by_doc = doc_rank_method(base, w, doc_of, 0)("q", cands)
    assert by_doc == {"a#1": pytest.approx(0.5), "a#2": pytest.approx(0.5 * 0.5)}  # x normalised base score

    # feedback: "zeta" is not in the query but in the best section, so the section that only has "zeta" is found
    text = {"a#1": "alpha zeta zeta", "a#2": "beta", "b#1": "zeta gamma", "c#1": "delta"}
    index = BM25(text)
    assert "b#1" not in index.scores("alpha")
    assert "b#1" in rm3_method(lambda _q, _c: {"a#1": 1.0}, index, text, top=1, terms=2)("alpha", cands)


def test_edges_made_without_an_llm() -> None:
    from impact.nollm_edges import cochange_edges, term_edges, terms_of

    assert terms_of("Set `kubectl apply` with --dry-run on a StatefulSet at spec.replicas or 1.20") == {
        "kubectl apply",
        "--dry-run",
        "statefulset",
        "spec.replicas",
    }
    doc_of = {"a#1": "a", "a#2": "a", "b#1": "b", "c#1": "c", "d#1": "d"}
    text = {"a#1": "`foo-bar` x", "a#2": "`foo-bar`", "b#1": "uses `foo-bar`", "c#1": "`common`", "d#1": "`common`"}
    text = {s: t + " `everywhere`" for s, t in text.items()}  # in all 4 pages: over df_max 2, no edge
    got = {(e["source"], e["target"]) for e in term_edges(text, doc_of, df_max=2, top_k=5)}
    assert got == {("a#1", "b#1"), ("a#2", "b#1"), ("c#1", "d#1")}  # never inside one page

    commits = [["p", "q"], ["p", "q", "r"], ["p"], ["q", "zz-not-a-page"], ["p", "q", "r", "s"]]
    edges, info = cochange_edges(commits, {"p", "q", "r", "s"}, min_count=2, max_files=3)
    assert [(e["source"], e["target"], e["count"]) for e in edges] == [("p", "q", 2)]
    assert edges[0]["weight"] == pytest.approx(2 / 3, abs=1e-3) and info["left out: more than max_files pages"] == 1


def test_g3_control_edges() -> None:
    from impact.g3_controls import control_edges

    rows = [
        {"source": f"p#{i}", "target": f"p#{i + d}", "outcome": o, "window_distance": d}
        for d, outcomes in {1: ["edge", "edge", "no", "no", "no"], 2: ["edge", "no", "no"], 3: ["no", "no"]}.items()
        for i, o in enumerate(outcomes)
    ]
    rows.append({"source": "p#9", "target": "p#8", "outcome": "yes_evidence_missing", "window_distance": 1})
    got = control_edges(rows, samples=2, seed=1)
    assert len(got["WINDOW"]) == len(rows)  # every judged pair
    real = {(r["source"], r["target"]) for r in rows if r["outcome"] == "edge"}
    distance = {(r["source"], r["target"]): r["window_distance"] for r in rows}
    for kind in ("NOEDGE1", "NOEDGE2"):
        pairs = [(e["source"], e["target"]) for e in got[kind]]
        assert len(set(pairs)) == 3 and not real & set(pairs)  # as many as DEPENDS, none of them a DEPENDS edge
        assert sorted(distance[p] for p in pairs) == [1, 1, 2]  # same count per distance; distance 3 has no edge
        assert all(e["edge_type"] == kind for e in got[kind])
    assert got == control_edges(list(reversed(rows)), samples=2, seed=1)  # same seed, any file order: same sample


def test_recall_within_a_token_budget() -> None:
    from impact.harness import budget_recall

    tokens = {"a": 100, "b": 300, "c": 50, "d": 500}
    got = budget_recall(["a", "b", "c", "d"], frozenset({"a", "c", "d"}), tokens, [100, 399, 450, 2000])
    assert got["recall@100t"] == round(1 / 3, 4)  # a fits exactly
    assert got["recall@399t"] == round(1 / 3, 4)  # b would pass 399: packing stops, c is not reached
    assert got["recall@450t"] == round(2 / 3, 4)  # a, b, c = 450
    assert got["recall@2000t"] == 1.0 and got["tokens_all_found"] == 950
    assert budget_recall(["a"], frozenset({"a", "d"}), tokens, [100])["tokens_all_found"] is None  # d not ranked


def test_t2_on_the_page_of_a_t1() -> None:
    from impact.t2_same_page import cell, split_gold

    ranks = {"a.md#t1": 1, "a.md#dep": 23, "a.md#dep2": None, "b.md#far": 4}
    groups = split_gold(ranks, {"a.md#t1"})
    assert groups == {"t1": ["a.md#t1"], "t2_same": ["a.md#dep", "a.md#dep2"], "t2_other": ["b.md#far"]}
    assert cell(ranks, {"a.md#t1"}, "a.md#dep", 10) == "T1 found, T2 missed"
    assert cell(ranks, {"a.md#t1"}, "a.md#dep", 50) == "T1 found, T2 found"
    assert cell(ranks, {"a.md#t1"}, "a.md#dep2", 50) == "T1 found, T2 missed"  # not ranked counts as missed

"""Unit tests for G4 term handling and candidate matching (no LLM, no model download)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from depgraph.core.errors import StopRuleError
from depgraph.pipeline.g4_depends_cross import (
    build_index,
    clean_terms,
    match_candidates,
    nearest_defined,
    normalise_term,
    term_idf,
    unique_terms,
)


def test_normalise_term():
    assert normalise_term("`RestartPolicy`") == "restartpolicy"
    assert normalise_term("Restart  Policies") == "restart policy"
    assert normalise_term("init containers") == "init container"
    assert normalise_term("kubelet") == "kubelet"
    assert normalise_term("Status") == "status"  # -us kept
    assert normalise_term("PodDisruptionBudgets") == "poddisruptionbudget"
    assert normalise_term("  ") == ""


def test_normalise_term_keeps_thai_marks():
    assert normalise_term("ผู้ใช้งาน") == "ผู้ใช้งาน"
    assert normalise_term("ที่อยู่") == "ที่อยู่"
    assert normalise_term("ที่") != normalise_term("ท")
    assert normalise_term("`API` ของระบบ") == "api ของระบบ"
    assert normalise_term("นโยบาย (การคืนเงิน)") == "นโยบาย การคืนเงิน"
    assert normalise_term("Restart Policies") == "restart policy"  # English unchanged


def test_clean_terms_dedupes_limits_and_drops_junk():
    raw = ["Pod", "pods", "", None, 3, "kubelet", "Node", "node"]
    assert clean_terms(raw, 10) == ["Pod", "kubelet", "Node"]
    assert clean_terms(raw, 2) == ["Pod", "kubelet"]
    assert clean_terms("not a list", 10) == []


DU = {
    "a.md#use": {"defines": [], "uses": ["Pods", "restart policy", "node affinity"]},
    "b.md#pod": {"defines": ["Pod"], "uses": []},
    "b.md#rp": {"defines": ["restartPolicy"], "uses": []},
    "c.md#pod": {"defines": ["pod"], "uses": []},
    "a.md#local": {"defines": ["restart policy"], "uses": ["Pod"]},  # same doc as a.md#use
    "c.md#aff": {"defines": ["Node affinity"], "uses": ["node affinity"]},  # uses what it defines itself
    "d.md#svc": {"defines": ["Service"], "uses": []},  # a page that never names a Pod: "pod" is not in every doc
}
DOC = {k: k.split("#")[0] for k in DU}


def test_exact_match_across_documents_only():
    cands = match_candidates(DU, DOC, similar={}, per_section=10)
    pairs = {(c.source, c.target, c.match) for c in cands}
    assert ("a.md#use", "b.md#pod", "exact") in pairs
    assert ("a.md#use", "c.md#pod", "exact") in pairs
    assert ("a.md#use", "c.md#aff", "exact") in pairs
    assert not any(s.split("#")[0] == t.split("#")[0] for s, t, _ in pairs)  # never the same document
    assert not any(s == "c.md#aff" for s, _, _ in pairs)  # own definitions skipped
    # "restart policy" vs "restartPolicy" do not match exactly: only via embedding
    assert ("a.md#use", "b.md#rp", "exact") not in pairs


def test_embedding_match_and_best_term_per_pair():
    similar = {"restart policy": [("restartpolicy", 0.95)]}
    cands = {(c.source, c.target): c for c in match_candidates(DU, DOC, similar, per_section=10)}
    c = cands[("a.md#use", "b.md#rp")]
    assert c.match == "embedding" and c.score == 0.95
    assert c.matched_term == "restart policy" and c.defined_term == "restartPolicy"


def test_per_section_cap_prefers_specific_terms():
    similar = {"restart policy": [("restartpolicy", 0.95)]}
    cands = match_candidates(DU, DOC, similar, per_section=2)
    mine = [c for c in cands if c.source == "a.md#use"]
    # score x IDF over 4 docs: restartPolicy (1 doc) 0.95 x ln 5/1 > node affinity (2) ln 5/2 > pod (3) ln 5/3
    assert [(c.target, c.match) for c in mine] == [("b.md#rp", "embedding"), ("c.md#aff", "exact")]
    assert mine[0].term_idf == round(math.log(5), 6)


def test_term_in_every_document_ranks_last_but_still_matches():
    du = {k: v for k, v in DU.items() if k != "d.md#svc"}  # now a, b and c all name "pod"
    doc = {k: v for k, v in DOC.items() if k in du}
    assert 0 < term_idf(du, doc)["pod"] < term_idf(du, doc)["node affinity"]
    mine = [c for c in match_candidates(du, doc, similar={}, per_section=10) if c.source == "a.md#use"]
    assert mine[0].target == "c.md#aff"  # the specific term first
    assert {c.target for c in mine[1:]} == {"b.md#pod", "c.md#pod"}  # "pod" kept, behind it


def test_min_idf_drops_common_terms_but_not_a_two_page_link():
    du = {k: v for k, v in DU.items() if k != "d.md#svc"}  # a, b and c all name "pod": IDF ln 4/3 = 0.29
    doc = {k: v for k, v in DOC.items() if k in du}
    cands = match_candidates(du, doc, similar={}, per_section=10, min_idf=0.3)
    assert not any(normalise_term(c.defined_term) == "pod" for c in cands)
    assert ("a.md#use", "c.md#aff") in {(c.source, c.target) for c in cands}  # node affinity: ln 4/2 = 0.69
    two = {"x.md#use": {"defines": [], "uses": ["Pod"]}, "y.md#pod": {"defines": ["Pod"], "uses": []}}
    two_doc = {k: k.split("#")[0] for k in two}  # the configs' 0.25: in both pages of two, ln 3/2 = 0.41
    assert [c.target for c in match_candidates(two, two_doc, {}, per_section=5, min_idf=0.25)] == ["y.md#pod"]
    three = {**two, "z.md#use": {"defines": [], "uses": ["Pod"]}}  # in all 3 pages: ln 4/3 = 0.29, still matched
    three_doc = {k: k.split("#")[0] for k in three}
    got = {(c.source, c.target) for c in match_candidates(three, three_doc, {}, per_section=5, min_idf=0.25)}
    assert got == {("x.md#use", "y.md#pod"), ("z.md#use", "y.md#pod")}


def test_indexes_and_nearest_defined():
    assert build_index(DU, "defines")["pod"] == [("b.md#pod", "Pod"), ("c.md#pod", "pod")]
    used, defined = unique_terms(DU, "uses"), unique_terms(DU, "defines")
    sims = np.zeros((len(used), len(defined)))
    sims[used.index("restart policy"), defined.index("restartpolicy")] = 0.93
    near = nearest_defined(
        used, defined, sims, 0.9, {t: i for i, t in enumerate(used)}, {t: i for i, t in enumerate(defined)}
    )
    assert near == {"restart policy": [("restartpolicy", 0.93)]}


def test_ties_broken_by_section_cosine_not_by_page_path():
    du = {
        "z.md#use": {"defines": [], "uses": ["Pod"]},
        "a.md#pod": {"defines": ["Pod"], "uses": []},  # sorts first alphabetically
        "m.md#pod": {"defines": ["Pod"], "uses": []},
    }
    doc = {k: k.split("#")[0] for k in du}
    cos = {("z.md#use", "a.md#pod"): 0.81, ("z.md#use", "m.md#pod"): 0.93}
    got = match_candidates(du, doc, {}, per_section=1, section_cosine=lambda a, b: cos[(a, b)])
    assert [c.target for c in got] == ["m.md#pod"]
    assert got[0].section_cosine == 0.93


# ---------------------------------------------------------------- def-use step (fake client, no server)


class _ScriptedClient:
    """Returns the scripted parsed answers in order; the first call is a cache hit."""

    def __init__(self, answers: list[object]):
        self.answers = answers
        self.calls = 0

    def call(self, prompt, **fields):
        from depgraph.clients.llm import CallResult

        self.calls += 1
        k = self.calls
        return CallResult(f"k{k}", self.answers[k - 1], "raw", None, 10 * k, 2, 0.5 * k, "stop", cache_hit=k == 1)


def _sections(n: int) -> tuple[dict[str, dict], list[dict]]:
    nodes = {"d": {"node_id": "d", "node_type": "Document", "doc_id": "d", "heading_path": ["D"]}}
    secs = [{"node_id": f"d#{i}", "doc_id": "d", "heading_path": ["D", str(i)], "text": f"t{i}"} for i in range(n)]
    return nodes, secs


def test_def_use_stats_and_rows(cfg):
    from depgraph.pipeline.g4_depends_cross import extract_def_use

    nodes, secs = _sections(3)
    ok = {"defines": ["Pod", "pods"], "uses": ["Node", "pod"]}
    client = _ScriptedClient([ok, ok, {"defines": "x"}])
    rows, stopped, stats = extract_def_use(cfg, client, nodes, secs)  # type: ignore[arg-type]
    # conftest: stop_check_calls 4, so a 3-call step is checked after its 3rd call; 1/3 > stop_max_rate 0.25
    assert stopped == {"step": "def_use", "after_calls": 3, "parse_error": 1, "parse_error_rate": 0.3333, "limit": 0.25}
    assert list(stopped) == ["step", "after_calls", "parse_error", "parse_error_rate", "limit"]  # stdout order
    assert rows[0]["defines"] == ["Pod"] and rows[0]["uses"] == ["Node"] and rows[2]["parse_ok"] is False
    del stats["prompt"]
    assert stats == {
        "calls": 3,
        "cache_hits": 1,
        "new_calls": 2,
        "parse_error": 1,
        "parse_error_rate": 0.3333,
        "prompt_tokens": 60,
        "completion_tokens": 6,
        "llm_seconds_total": 3.0,
        "seconds_per_call_mean": 1.0,
        "seconds_per_call_median": 1.0,
        "sections_with_defines": 2,
        "sections_with_uses": 2,
        "defines_per_section_mean": 0.67,
        "uses_per_section_mean": 0.67,
    }


def test_def_use_goes_on_at_the_limit(cfg):
    from depgraph.pipeline.g4_depends_cross import extract_def_use

    nodes, secs = _sections(5)
    ok = {"defines": [], "uses": []}
    rows, stopped, stats = extract_def_use(cfg, _ScriptedClient([ok, ok, ok, None, None]), nodes, secs)  # type: ignore[arg-type]
    assert len(rows) == 5  # 1 of the first 4 = 0.25: not over the limit, so every section is asked
    assert stats["parse_error"] == 2 and stats["calls"] == 5
    # QA-015, D3: the rule is applied again over the whole step: 2 of 5 = 0.4 is over the limit
    assert stopped is not None and stopped["scope"] == "whole_run" and stopped["parse_error_rate"] == 0.4


def test_def_use_skips_short_sections(make_config, monkeypatch):
    import contextlib

    from depgraph.pipeline import g4_depends_cross as g4

    cfg = make_config(depends={"window": 5, "candidates_per_section": 5, "min_tokens": 20})
    nodes, secs = _sections(3)
    for s, n in zip(secs, (50, 3, 20), strict=True):
        s["n_tokens"] = n
    seen: list[list[str]] = []
    monkeypatch.setattr(g4, "load_nodes", lambda _cfg: {**nodes, **{s["node_id"]: s for s in secs}})
    monkeypatch.setattr(g4, "sections_of", lambda _nodes: secs)
    monkeypatch.setattr(g4, "LLMClient", lambda _cfg: contextlib.nullcontext())
    monkeypatch.setattr(
        g4, "extract_def_use", lambda c, cl, n, ss: seen.append([s["node_id"] for s in ss]) or ([], {"x": 1}, {})
    )
    with pytest.raises(StopRuleError):
        g4.run_g4(cfg)
    assert seen == [["d#0", "d#2"]]  # the 3-token heading gets no def-use call


def test_an_early_stop_keeps_the_previous_files(cfg, monkeypatch):
    """QA-016: a stopped G4 replaces nothing; before, it deleted the files before its first call."""
    import contextlib

    from depgraph.pipeline import g4_depends_cross as g4

    lay = cfg.layout
    for f in (lay.edges_depends_cross, lay.depends_cross_judgements, lay.depends_cross_unsure):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('{"old": true}\n', encoding="utf-8")
    nodes, secs = _sections(2)
    monkeypatch.setattr(g4, "load_nodes", lambda _cfg: {**nodes, **{s["node_id"]: s for s in secs}})
    monkeypatch.setattr(g4, "sections_of", lambda _nodes: secs)
    monkeypatch.setattr(g4, "LLMClient", lambda _cfg: contextlib.nullcontext())
    monkeypatch.setattr(g4, "extract_def_use", lambda *a: ([], {"step": "def_use"}, {}))
    with pytest.raises(StopRuleError):
        g4.run_g4(cfg)
    for f in (lay.edges_depends_cross, lay.depends_cross_judgements, lay.depends_cross_unsure):
        assert f.read_text(encoding="utf-8") == '{"old": true}\n'
    assert not lay.running("g4").exists()  # the step ended (a stop), so G5 may load the previous edges


def test_def_use_prompt_names_the_dataset_domain(cfg):
    import json

    from depgraph.clients.llm import load_prompt
    from depgraph.pipeline.g4_depends_cross import DEFAULT_DOMAIN, dataset_domain

    assert dataset_domain(cfg) == DEFAULT_DOMAIN  # no corpus yet
    cfg.corpus_dir.mkdir(parents=True, exist_ok=True)
    (cfg.corpus_dir / "manifest.json").write_text(json.dumps({"dataset": {"spec": {"domain": "ประกันภัย"}}}))
    assert dataset_domain(cfg) == "ประกันภัย"

    prompt = load_prompt(cfg.paths.prompts, "def_use_extract")
    text = prompt.user.substitute(domain=dataset_domain(cfg), title="T", heading="H", text="x")
    assert "ประกันภัย" in text and "Kubernetes" not in text + prompt.system

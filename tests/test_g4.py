"""Unit tests for G4 term handling and candidate matching (no LLM, no model download)."""

from __future__ import annotations

import numpy as np

from depgraph.terms import (build_index, clean_terms, match_candidates, nearest_defined, normalise_term,
                            unique_terms)


def test_normalise_term():
    assert normalise_term("`RestartPolicy`") == "restartpolicy"
    assert normalise_term("Restart  Policies") == "restart policy"
    assert normalise_term("init containers") == "init container"
    assert normalise_term("kubelet") == "kubelet"
    assert normalise_term("Status") == "status"       # -us kept
    assert normalise_term("PodDisruptionBudgets") == "poddisruptionbudget"
    assert normalise_term("  ") == ""


def test_clean_terms_dedupes_limits_and_drops_junk():
    raw = ["Pod", "pods", "", None, 3, "kubelet", "Node", "node"]
    assert clean_terms(raw, 10) == ["Pod", "kubelet", "Node"]
    assert clean_terms(raw, 2) == ["Pod", "kubelet"]
    assert clean_terms("not a list", 10) == []


DU = {
    "a.md#use":   {"defines": [], "uses": ["Pods", "restart policy", "node affinity"]},
    "b.md#pod":   {"defines": ["Pod"], "uses": []},
    "b.md#rp":    {"defines": ["restartPolicy"], "uses": []},
    "c.md#pod":   {"defines": ["pod"], "uses": []},
    "a.md#local": {"defines": ["restart policy"], "uses": ["Pod"]},   # same doc as a.md#use
    "c.md#aff":   {"defines": ["Node affinity"], "uses": ["node affinity"]},  # uses what it defines itself
}
DOC = {k: k.split("#")[0] for k in DU}


def test_exact_match_across_documents_only():
    cands = match_candidates(DU, DOC, similar={}, per_section=10)
    pairs = {(c.source, c.target, c.match) for c in cands}
    assert ("a.md#use", "b.md#pod", "exact") in pairs
    assert ("a.md#use", "c.md#pod", "exact") in pairs
    assert ("a.md#use", "c.md#aff", "exact") in pairs
    assert not any(s.split("#")[0] == t.split("#")[0] for s, t, _ in pairs)        # never the same document
    assert not any(s == "c.md#aff" for s, _, _ in pairs)                               # own definitions skipped
    # "restart policy" vs "restartPolicy" do not match exactly: only via embedding
    assert ("a.md#use", "b.md#rp", "exact") not in pairs


def test_embedding_match_and_best_term_per_pair():
    similar = {"restart policy": [("restartpolicy", 0.95)]}
    cands = {(c.source, c.target): c for c in match_candidates(DU, DOC, similar, per_section=10)}
    c = cands[("a.md#use", "b.md#rp")]
    assert c.match == "embedding" and c.score == 0.95
    assert c.matched_term == "restart policy" and c.defined_term == "restartPolicy"


def test_per_section_cap_prefers_exact_then_score_then_id():
    similar = {"restart policy": [("restartpolicy", 0.95)]}
    cands = match_candidates(DU, DOC, similar, per_section=2)
    mine = [c for c in cands if c.source == "a.md#use"]
    assert len(mine) == 2
    assert all(c.match == "exact" for c in mine)          # 1.0 exact beat the 0.95 embedding match
    assert [c.target for c in mine] == sorted(c.target for c in mine)


def test_indexes_and_nearest_defined():
    assert build_index(DU, "defines")["pod"] == [("b.md#pod", "Pod"), ("c.md#pod", "pod")]
    used, defined = unique_terms(DU, "uses"), unique_terms(DU, "defines")
    sims = np.zeros((len(used), len(defined)))
    sims[used.index("restart policy"), defined.index("restartpolicy")] = 0.93
    near = nearest_defined(used, defined, sims, 0.9, {t: i for i, t in enumerate(used)},
                           {t: i for i, t in enumerate(defined)})
    assert near == {"restart policy": [("restartpolicy", 0.93)]}


def test_ties_broken_by_section_cosine_not_by_page_path():
    du = {"z.md#use": {"defines": [], "uses": ["Pod"]},
          "a.md#pod": {"defines": ["Pod"], "uses": []},     # sorts first alphabetically
          "m.md#pod": {"defines": ["Pod"], "uses": []}}
    doc = {k: k.split("#")[0] for k in du}
    cos = {("z.md#use", "a.md#pod"): 0.81, ("z.md#use", "m.md#pod"): 0.93}
    got = match_candidates(du, doc, {}, per_section=1, section_cosine=lambda a, b: cos[(a, b)])
    assert [c.target for c in got] == ["m.md#pod"]
    assert got[0].section_cosine == 0.93

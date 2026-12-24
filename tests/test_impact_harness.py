"""experiments/impact: BM25, the two queries, ranking and the scores, on hand-made data."""

from __future__ import annotations

from pathlib import Path

from impact.audit_events import Event
from impact.bm25 import BM25, tokenize
from impact.harness import (
    KnowledgeBase,
    bootstrap_interval,
    build_cases,
    changed_lines,
    evaluate,
    rank,
    relabel,
    score_ranking,
    strip_front_matter,
    summarise_groups,
)


def _kb() -> KnowledgeBase:
    text = {
        "p/a.md#s": "A > S\nkubeadm writes manifests to /etc/kubernetes/manifests",
        "p/a.md#t": "A > T\nthe scheduler picks a node",
        "p/b.md#u": "B > U\nstatic pod manifests live in /etc/kubernetes/manifests on the node",
        "p/c.md#v": "C > V\nservices and ingress",
    }
    units = {s: {"unit_id": s, "unit_type": "section", "doc_id": s.split("#")[0], "parent_id": None} for s in text}
    return KnowledgeBase(doc_of={s: u["doc_id"] for s, u in units.items()}, text=text, units=units)


def _event(tmp_path: Path, dest: str, body: str, gold: tuple[str, ...]) -> Event:
    doc = tmp_path / f"{dest.replace('/', '_')}.md"
    doc.write_text(body, encoding="utf-8")
    return Event("e1", "synthetic", "new_knowledge", "conflicting", "human-verified", dest, gold, (), None, doc)


def test_tokenize_keeps_paths_whole_and_in_parts() -> None:
    toks = tokenize("See /etc/kubernetes/manifests and kube-apiserver v1.20")
    assert {"etc", "kubernetes", "manifests", "etc/kubernetes/manifests", "kube-apiserver", "v1.20"} <= set(toks)


def test_bm25_ranks_the_section_sharing_the_rare_term_first() -> None:
    kb = _kb()
    scores = BM25(kb.text).scores("where is /etc/kubernetes/manifests used by kubeadm")
    assert rank(scores, list(kb.text))[0] == "p/a.md#s"
    assert "p/c.md#v" not in scores  # shares no term
    assert BM25(kb.text).scores("zzz") == {}


def test_front_matter_and_changed_lines() -> None:
    assert strip_front_matter("---\ntitle: X\n---\nbody\n") == "body\n"
    assert strip_front_matter("no front matter") == "no front matter"
    assert changed_lines("same\n  new line\n\nsame", "same\nold line") == "  new line"


def test_cases_leave_out_the_destination_page_and_use_the_diff(tmp_path: Path) -> None:
    kb = _kb()
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("---\ntitle: A\n---\nold line\nkept line\n", encoding="utf-8")
    e = _event(
        tmp_path,
        "p/a.md",
        "---\ntitle: A\n---\nnew path /etc/kubernetes/static-pods\nkept line\n",
        ("p/b.md#u", "p/a.md#s"),
    )
    (case,) = build_cases(kb, [e], docs, "p/")
    assert case.queries["diff"] == "new path /etc/kubernetes/static-pods"
    assert "kept line" in case.queries["full"]
    assert all(not s.startswith("p/a.md") for s in case.candidates)
    assert case.gold == {"p/b.md#u"}  # a label in the page being replaced is not scored
    new = _event(tmp_path, "p/new.md", "brand new\n", ())
    (case2,) = build_cases(kb, [new], docs, "p/")
    assert case2.queries["diff"] == case2.queries["full"] and len(case2.candidates) == 4


def test_relabel_keeps_the_given_events_and_drops_unknown_sections(tmp_path: Path) -> None:
    e = _event(tmp_path, "p/a.md", "text\n", ("p/b.md#u",))
    (case,) = build_cases(_kb(), [e], None, "p/")
    (got,) = relabel([case], {"e1": {"gold": ["p/c.md#v", "p/a.md#s"], "drop": ["p/b.md#u"]}})
    assert got.candidates == case.candidates and got.gold == {"p/c.md#v"}  # dropped sections are still ranked over
    (row,) = evaluate([got], lambda _q, c: dict.fromkeys(c, 1.0), "full", _kb().doc_of)
    assert row["top"] == ["p/c.md#v"]
    assert relabel([case], {"other": {"gold": [], "drop": []}}) == []


def test_score_ranking() -> None:
    doc_of = {"a#1": "a", "a#2": "a", "b#1": "b", "c#1": "c"}
    s = score_ranking(["c#1", "a#2", "b#1"], frozenset({"a#2", "b#1"}), doc_of)
    assert s["reciprocal_rank"] == 0.5 and s["rank_all_found"] == 3
    assert s["recall@5"] == 1.0 and s["precision@5"] == 0.4 and s["doc_recall@5"] == 1.0
    missing = score_ranking(["c#1"], frozenset({"a#1"}), doc_of)
    assert missing["reciprocal_rank"] == 0.0 and missing["rank_all_found"] is None and missing["recall@50"] == 0.0


def test_evaluate_skips_unlabelled_events_and_summarises(tmp_path: Path) -> None:
    kb = _kb()
    labelled = _event(tmp_path, "p/new.md", "kubeadm now writes to /etc/kubernetes/manifests", ("p/b.md#u",))
    unlabelled = _event(tmp_path, "p/other.md", "nothing to flag", ())
    cases = build_cases(kb, [labelled, unlabelled], None, "p/")
    index = BM25(kb.text)
    rows = evaluate(cases, lambda q, _c: index.scores(q), "full", kb.doc_of)
    assert len(rows) == 1 and rows[0]["recall@5"] == 1.0
    summary = summarise_groups(rows)
    assert summary["all"]["events"] == 1 and summary["human_checked"]["events"] == 1
    assert summary["by_type"]["synthetic|new_knowledge|conflicting"]["recall@5"] == 1.0
    assert summarise_groups([])["all"] == {"events": 0}


def test_bootstrap_interval_is_seeded_and_brackets_the_mean() -> None:
    vals = [0.0, 0.5, 1.0, 1.0]
    lo, hi = bootstrap_interval(vals, seed=13)
    assert (lo, hi) == bootstrap_interval(vals, seed=13)
    assert lo <= 0.625 <= hi


def test_within_cases_keep_candidates_on_the_trigger_page() -> None:
    from impact.harness import build_within_cases

    kb = _kb()
    page = sorted(s for s, d in kb.doc_of.items() if d == kb.doc_of[min(kb.doc_of)])
    other = sorted(s for s in kb.doc_of if s not in page)
    row = {
        "case_id": "c1", "source": "git", "split": "dev", "doc_id": kb.doc_of[page[0]], "trigger_section": page[0],
        "gold_sections": page[1:2], "drop_sections": [], "query_full": "f", "query_diff": "d", "label_quality": "x",
    }  # fmt: skip
    (case,) = build_within_cases(kb, [row, {**row, "case_id": "c2", "split": "test"}], "dev")
    assert case.candidates == tuple(page[1:]) and case.gold == frozenset(page[1:2])
    assert case.queries == {"full": "f", "diff": "d"} and case.event.source == "within-git"
    try:
        build_within_cases(kb, [{**row, "gold_sections": other[:1]}], "dev")
    except ValueError:
        pass
    else:
        raise AssertionError("gold on another page must be refused")

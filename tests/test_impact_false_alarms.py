"""experiments/impact/false_alarms.py and run_impact's cut-off flags (D4, decision 114), on hand-made rankings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import run_impact
from impact.audit_events import Event
from impact.false_alarms import choose, flagged, gates_of, kinds_for, mean_recall, measure
from impact.harness import Case

DOC_OF = {s: s.split("#")[0] for s in ("a#1", "a#2", "b#1", "b#2", "c#1", "c#2")}


def _case(eid: str, gold: tuple[str, ...], quality: str = "human-verified") -> Case:
    e = Event(eid, "synthetic", "new_knowledge", "x" if gold else "additive", quality, "d", gold, (), None, Path("."))
    return Case(event=e, queries={"full": "", "diff": ""}, candidates=tuple(DOC_OF), gold=frozenset(gold))


CASES = [_case("e1", ("a#1",)), _case("e2", ("b#1", "b#2")), _case("e3", ())]
RANKED = {  # best first; a no-gold event (e3) whose scores are all low
    "e1": [("a#1", 0.9), ("b#1", 0.5), ("c#1", 0.2)],
    "e2": [("c#1", 0.8), ("b#1", 0.7), ("a#2", 0.6), ("b#2", 0.4)],
    "e3": [("c#2", 0.3), ("a#1", 0.1)],
}


def test_score_cut_off_is_the_highest_threshold_reaching_the_target() -> None:
    # recall at 0.7: e1 1, e2 1/2 -> 0.75; at 0.4: both 1
    assert choose("score", CASES, RANKED, 0.75) == {"kind": "score", "tau": 0.7}
    assert choose("score", CASES, RANKED, 1.0) == {"kind": "score", "tau": 0.4}
    assert mean_recall({"kind": "score", "tau": 0.4}, CASES, RANKED) == 1.0


def test_rank_cut_off_is_the_smallest_k_and_always_flags_on_a_no_gold_event() -> None:
    rule = choose("rank", CASES, RANKED, 1.0)
    assert rule == {"kind": "rank", "k": 4}  # b#2 is 4th in e2
    m = measure(rule, CASES, RANKED, DOC_OF)
    assert m["scorable"] == {"events": 2, "recall": 1.0, "precision": 0.4167, "flagged_mean": 3.5}
    ng = m["no_gold"]["all"]
    assert ng["events"] == 1 and ng["flagged_mean"] == 2.0 and ng["none_flagged_share"] == 0.0
    assert ng["docs_flagged_mean"] == 2.0


def test_a_score_cut_off_can_flag_nothing_on_a_no_gold_event() -> None:
    m = measure(choose("score", CASES, RANKED, 1.0), CASES, RANKED, DOC_OF)
    assert m["no_gold"]["all"]["none_flagged_share"] == 1.0 and m["no_gold"]["all"]["flagged_mean"] == 0.0
    assert set(m["no_gold"]["by_type"]) == {"synthetic|new_knowledge|additive"}


def test_gate_keeps_the_top_k_above_the_embed_threshold_with_fewest_flags() -> None:
    gates = gates_of({e: [(s, v) for s, v in r] for e, r in RANKED.items()})  # the method is its own gate here
    rule = choose("gate", CASES, RANKED, 1.0, gates)
    assert rule == {"kind": "gate", "k": 10, "tau": 0.4}
    assert flagged(rule, RANKED["e3"], gates["e3"]) == []
    assert choose("gate", CASES, RANKED, 1.0, None) is None  # no embed method, no gate


def test_a_target_never_reached_is_reported_with_recall_when_everything_ranked_is_flagged() -> None:
    short = {**RANKED, "e2": [("b#1", 0.7)]}  # b#2 is never ranked
    assert choose("rank", CASES, short, 1.0) is None
    assert measure(None, CASES, short, DOC_OF) == {
        "cutoff": None,
        "note": "target recall not reached",
        "recall_all_ranked": 0.75,
    }


def test_which_rules_a_method_gets() -> None:
    assert kinds_for("embed", True) == ["score"]
    assert kinds_for("rrf", True) == ["rank", "gate"] and kinds_for("bm25", False) == ["rank"]


# ---------------------------------------------------------------- the command line


def _dataset(tmp_path: Path) -> tuple[Path, Path]:
    corpus, dataset = tmp_path / "corpus", tmp_path / "ds"
    units = [
        {"unit_id": d, "doc_id": d, "unit_type": "document", "heading_path": [d], "text": "", "parent_id": None}
        for d in ("p/a.md", "p/b.md")
    ] + [
        {"unit_id": "p/a.md#s", "doc_id": "p/a.md", "unit_type": "section", "heading_path": ["A"],
         "text": "the kubelet port is 10250", "parent_id": "p/a.md"},
        {"unit_id": "p/b.md#t", "doc_id": "p/b.md", "unit_type": "section", "heading_path": ["B"],
         "text": "ingress classes", "parent_id": "p/b.md"},
    ]  # fmt: skip
    corpus.mkdir()
    (corpus / "units.jsonl").write_text("\n".join(json.dumps(u) for u in units) + "\n", encoding="utf-8")
    incoming = dataset / "eval" / "incoming_documents"
    index = []
    for eid, gold, body in (("e1", ["p/a.md#s"], "kubelet port 10250 changed"), ("e2", [], "a new glossary entry")):
        folder = incoming / "new_knowledge" / eid
        folder.mkdir(parents=True)
        (folder / "document.md").write_text(body + "\n", encoding="utf-8")
        exp = {"document_path_in_kb": f"kb/docs/new-{eid}.md", "must_flag_units": gold, "label_quality": "gold"}
        (folder / "expected.json").write_text(json.dumps(exp), encoding="utf-8")
        index.append({"event_id": eid, "source": "s", "split": "dev", "upload_as": "new_knowledge",
                      "folder": f"incoming_documents/new_knowledge/{eid}"})  # fmt: skip
    (incoming / "index.jsonl").write_text("\n".join(json.dumps(r) for r in index) + "\n", encoding="utf-8")
    (dataset / "docs").mkdir()
    return corpus, dataset


def _args(corpus: Path, dataset: Path, out: Path, *more: str) -> list[str]:
    return ["--corpus", str(corpus), "--dataset", str(dataset), "--kb-prefix", "kb/docs/", "--id-prefix", "p/",
            "--queries", "full", "--out", str(out), *more]  # fmt: skip


def test_cut_offs_chosen_on_dev_are_written_and_applied_unchanged(tmp_path: Path) -> None:
    corpus, dataset = _dataset(tmp_path)
    assert run_impact.run(_args(corpus, dataset, tmp_path / "dev", "--target-recall", "1.0")) == 0
    cut = json.loads((tmp_path / "dev" / "cutoffs.json").read_text(encoding="utf-8"))
    assert cut["split"] == "dev" and cut["cutoffs"] == {"bm25/full": {"rank": {"kind": "rank", "k": 1}}}
    chosen = json.loads((tmp_path / "dev" / "summary.json").read_text(encoding="utf-8"))
    fa = chosen["false_alarms"]["methods"]["bm25/full"]["rank"]
    assert fa["scorable"]["recall"] == 1.0 and fa["no_gold"]["all"]["events"] == 1
    assert set(fa["sensitivity"]) == {"0.6", "0.9"}
    assert "summary" in chosen and chosen["summary"]["bm25/full"]["all"]["recall@5"] == 1.0  # unchanged fields

    cut_file = tmp_path / "dev" / "cutoffs.json"
    assert run_impact.run(_args(corpus, dataset, tmp_path / "again", "--cutoffs", str(cut_file))) == 0
    again = json.loads((tmp_path / "again" / "summary.json").read_text(encoding="utf-8"))["false_alarms"]
    assert again["methods"]["bm25/full"]["rank"]["cutoff"] == {"kind": "rank", "k": 1}
    assert not (tmp_path / "again" / "cutoffs.json").exists()  # applying never chooses

    from impact.report import write_report

    assert "## False alarms at a cut-off" in write_report(tmp_path / "dev").read_text(encoding="utf-8")


def test_cut_offs_are_never_chosen_on_test(tmp_path: Path) -> None:
    corpus, dataset = _dataset(tmp_path)
    with pytest.raises(SystemExit, match="chosen on dev only"):
        run_impact.run(_args(corpus, dataset, tmp_path / "x", "--split", "test", "--target-recall", "0.8"))
    with pytest.raises(SystemExit):  # argparse: not allowed together
        run_impact.run(_args(corpus, dataset, tmp_path / "x", "--target-recall", "0.8", "--cutoffs", "c.json"))
    assert not (tmp_path / "x").exists()


def test_without_a_cut_off_flag_the_summary_is_as_before(tmp_path: Path) -> None:
    corpus, dataset = _dataset(tmp_path)
    assert run_impact.run(_args(corpus, dataset, tmp_path / "plain")) == 0
    assert "false_alarms" not in json.loads((tmp_path / "plain" / "summary.json").read_text(encoding="utf-8"))

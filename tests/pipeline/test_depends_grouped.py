"""The grouped DEPENDS judge: grouping pairs by section A, and one call's answer split into a verdict per B."""

from __future__ import annotations

import json
from typing import Any

import pytest

from conftest import REPO
from depgraph.clients.llm import CallResult, load_prompt
from depgraph.pipeline.depends import call_stats, group_pairs, judge_group

PROMPT = load_prompt(REPO / "prompts", "depends_grouped")


def _node(nid: str, order: int, text: str, n_tokens: int = 10, doc: str = "d") -> dict[str, Any]:
    return {"node_id": nid, "node_type": "Section", "doc_id": doc, "order": order, "heading_path": ["Page", nid],
            "text": text, "n_tokens": n_tokens}  # fmt: skip


NODES: dict[str, dict[str, Any]] = {
    "d": {"node_id": "d", "node_type": "Document", "doc_id": "d", "heading_path": ["Page"], "text": "..."},
    "d#a": _node("d#a", 0, "Set the replica count of the reconciler to three for batch work."),
    "d#b": _node("d#b", 1, "The reconciler restarts a failed object every ten seconds."),
    "d#c": _node("d#c", 2, "A replica count is the number of copies the reconciler keeps running."),
    "d#e": _node("d#e", 3, "Gateways route traffic to every copy that is ready."),
}
B = ["d#b", "d#c", "d#e"]


class Client:
    """Returns one scripted answer per call and renders the real prompt with the fields it was given."""

    def __init__(self, parsed: Any, done_reason: str = "stop", prompt_tokens: int | None = 301,
                 completion_tokens: int | None = 92, seconds: float | None = 3.0):  # fmt: skip
        self.parsed, self.done_reason = parsed, done_reason
        self.tokens, self.seconds = (prompt_tokens, completion_tokens), seconds
        self.rendered: list[str] = []

    def call(self, prompt, **fields):  # type: ignore[no-untyped-def]
        self.rendered.append(prompt.user.substitute(**fields))  # a missing placeholder raises KeyError
        return CallResult("key1", self.parsed, "raw", None, *self.tokens, self.seconds, self.done_reason, False)


def _entry(label: str, depends: str, ev_a: str = "", ev_b: str = "") -> dict[str, str]:
    return {"b": label, "depends": depends, "reason": "r", "evidence_a": ev_a, "evidence_b": ev_b}


def _run(parsed: Any, **kw: Any) -> tuple[list, Client]:
    client = Client(parsed, **kw)
    return judge_group(client, PROMPT, NODES, "d#a", B), client  # type: ignore[arg-type]


# ---------------------------------------------------------------- group_pairs


def test_group_pairs_groups_by_a_in_first_seen_order_with_bs_in_document_order():
    pairs = [("d#c", "d#a", 2), ("d#a", "d#e", 3), ("d#a", "d#b", 1), ("d#c", "d#b", 1), ("d#a", "d#c", 2)]
    assert group_pairs(pairs, NODES, 1000) == [("d#c", ["d#a", "d#b"]), ("d#a", ["d#b", "d#c", "d#e"])]


def test_group_pairs_splits_at_the_token_limit_and_repeats_a():
    nodes = {**NODES, "d#a": {**NODES["d#a"], "n_tokens": 40}}  # A 40 + each B 10
    pairs = [("d#a", b, 1) for b in B]
    assert group_pairs(pairs, nodes, 60) == [("d#a", ["d#b", "d#c"]), ("d#a", ["d#e"])]
    assert group_pairs(pairs, nodes, 50) == [("d#a", ["d#b"]), ("d#a", ["d#c"]), ("d#a", ["d#e"])]


def test_a_single_pair_over_the_limit_stays_a_group_of_one():
    nodes = {**NODES, "d#b": {**NODES["d#b"], "n_tokens": 9000}}
    assert group_pairs([("d#a", "d#b", 1), ("d#a", "d#c", 2)], nodes, 6000) == [("d#a", ["d#b"]), ("d#a", ["d#c"])]


def test_group_pairs_is_deterministic_and_keeps_every_pair_once():
    pairs = [(a, b, 1) for a in NODES if a != "d" for b in NODES if b not in ("d", a)]
    first = group_pairs(pairs, NODES, 25)
    assert first == group_pairs(list(pairs), NODES, 25)
    assert sorted((a, b) for a, bs in first for b in bs) == sorted((a, b) for a, b, _ in pairs)


# ---------------------------------------------------------------- judge_group


def test_prompt_lists_every_b_under_its_label_and_no_placeholder_is_left():
    _, client = _run({"judgements": []})
    (text,) = client.rendered
    assert "3 other sections labelled B1, B2, B3" in text and "${" not in text
    for label, b in zip(["B1", "B2", "B3"], B, strict=True):
        assert f"<<<{label}\n{NODES[b]['text']}\n{label}>>>" in text
    assert "does not itself state the detail" in text  # the per-pair criteria, copied


def test_all_no():
    js, _ = _run({"judgements": [_entry(lb, "no") for lb in ("B1", "B2", "B3")]})
    assert [j.outcome for j in js] == ["no"] * 3 and [j.target for j in js] == B


def test_several_yes_each_checked_against_its_own_b():
    js, _ = _run({"judgements": [
        _entry("B1", "yes", "Set the replica count", "restarts a failed object every ten seconds"),
        _entry("B2", "yes", "Set the replica count", "the number of copies the reconciler keeps"),
        _entry("B3", "no"),
    ]})  # fmt: skip
    assert [j.outcome for j in js] == ["edge", "edge", "no"]
    assert js[1].evidence_b == "the number of copies the reconciler keeps"


def test_a_quote_not_found_in_that_b_is_evidence_missing():
    # B2's quote is real text, but of B1: each quote is checked against its own B only
    b2 = _entry("B2", "yes", "Set the replica count", "restarts a failed object every ten")
    js, _ = _run({"judgements": [_entry("B1", "no"), b2, _entry("B3", "no")]})
    assert js[1].outcome == "yes_evidence_missing" and js[1].evidence_a_found and not js[1].evidence_b_found


def test_a_missing_or_duplicated_b_is_a_parse_error_for_that_b_only():
    js, _ = _run({"judgements": [_entry("B1", "no"), _entry("B3", "no"), _entry("B3", "unsure")]})
    assert [j.outcome for j in js] == ["no", "parse_error", "parse_error"]


def test_an_unknown_label_is_ignored_and_an_invalid_depends_is_a_parse_error():
    js, _ = _run({"judgements": [_entry("B1", "maybe"), _entry(" B2 ", "unsure"), _entry("B9", "yes"),
                                 _entry("B3", "No")]})  # fmt: skip
    assert [j.outcome for j in js] == ["parse_error", "unsure", "no"]


@pytest.mark.parametrize("parsed", [None, {"depends": "no"}, {"judgements": "none"}, [1, 2]])
def test_an_answer_without_a_judgements_list_is_a_parse_error_for_every_b(parsed):
    js, _ = _run(parsed)
    assert [j.outcome for j in js] == ["parse_error"] * 3


def test_a_truncated_answer_is_a_parse_error_for_every_b_even_if_it_parsed():
    js, _ = _run({"judgements": [_entry(lb, "no") for lb in ("B1", "B2", "B3")]}, done_reason="length")
    assert [j.outcome for j in js] == ["parse_error"] * 3 and all(j.done_reason == "length" for j in js)


def test_the_call_s_tokens_and_seconds_are_split_so_the_totals_stay_true():
    js, _ = _run({"judgements": [_entry(lb, "no") for lb in ("B1", "B2", "B3")]})
    assert [j.prompt_tokens for j in js] == [101, 100, 100] and [j.completion_tokens for j in js] == [31, 31, 30]
    stats = call_stats(js)
    assert (stats["prompt_tokens"], stats["completion_tokens"], stats["calls"]) == (301, 92, 3)
    assert sum(j.seconds for j in js) == pytest.approx(3.0)
    assert {(j.extra["group_call_id"], j.extra["group_size"]) for j in js} == {("key1", 3)}
    assert [j.extra["group_label"] for j in js] == ["B1", "B2", "B3"]


def test_records_keep_every_per_pair_field_and_only_add_new_ones():
    js, _ = _run({"judgements": [_entry(lb, "no") for lb in ("B1", "B2", "B3")]}, prompt_tokens=None, seconds=None)
    per_pair_fields = {"source", "target", "outcome", "answer", "reason", "evidence_a", "evidence_b",
                       "evidence_a_found", "evidence_b_found", "llm_call_id", "prompt_tokens", "completion_tokens",
                       "seconds", "done_reason"}  # fmt: skip
    rec = js[0].record()
    assert per_pair_fields <= rec.keys() and rec.keys() - per_pair_fields == {"group_call_id", "group_size",
                                                                              "group_label"}  # fmt: skip
    assert rec["prompt_tokens"] is None and rec["seconds"] is None
    json.dumps(rec)


def test_matched_terms_name_the_term_per_b():
    client = Client({"judgements": [_entry(lb, "no") for lb in ("B1", "B2", "B3")]})
    js = judge_group(client, PROMPT, NODES, "d#a", B, ["reconciler", None, "copy"])  # type: ignore[arg-type]
    assert 'uses the term "reconciler" and section B1 explains it' in client.rendered[0]
    assert "section B2 explains" not in client.rendered[0]
    assert [j.extra.get("matched_term") for j in js] == ["reconciler", None, "copy"]

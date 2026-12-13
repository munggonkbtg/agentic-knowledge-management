"""Unit tests for G3: evidence check, JSON parsing, window pairs, judgement outcomes, LLM cache."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import chat_answer
from depgraph.core.config import load_config
from depgraph.shared.depends import failure_rates, judge, quote_found, window_pairs
from depgraph.shared.llm import LLMClient, load_prompt, parse_json_object, strip_thinking

REPO = Path(__file__).resolve().parent.parent
TEXT = (
    "### Restart policy\n\nThe `restartPolicy` field applies to **all containers** in the Pod.\n"
    "Values: Always, OnFailure."
)


# ---------------------------------------------------------------- evidence


@pytest.mark.parametrize(
    "quote",
    [
        "The restartPolicy field applies to all containers in the Pod",  # markup dropped by the model
        "The `restartPolicy` field applies to **all containers** in the Pod.",
        '"applies to all containers in the Pod."',  # quote marks, trailing period
        "...field applies to all containers...",  # ellipses at the ends
        "in the Pod. Values: Always",  # crosses a line break
    ],
)
def test_quote_found_tolerates_markup_whitespace_and_trim(quote):
    assert quote_found(quote, TEXT)


@pytest.mark.parametrize(
    "quote",
    [
        "The restartPolicy field applies to every container in the Pod",  # a word changed
        "the restartpolicy field applies",  # case changed
        "Pod",  # too short
        "",
        None,
    ],
)
def test_quote_not_found_when_changed_short_or_missing(quote):
    assert not quote_found(quote, TEXT)


# ---------------------------------------------------------------- parsing


def test_parse_strips_thinking_and_fences():
    raw = '<think>maybe {"depends": "no"}</think>\n```json\n{"depends": "yes", "reason": "a {b} \\"c\\""}\n```'
    assert parse_json_object(raw) == {"depends": "yes", "reason": 'a {b} "c"'}


def test_parse_unclosed_think_and_garbage():
    assert strip_thinking("<think>still thinking") == ""
    assert parse_json_object("no json here") is None
    assert parse_json_object('{"depends": "yes",') is None


# ---------------------------------------------------------------- pairs


def test_window_pairs_both_directions_within_window_only():
    secs = [{"node_id": f"d#{i}", "doc_id": "d", "order": i} for i in range(4)] + [
        {"node_id": "e#0", "doc_id": "e", "order": 0}
    ]
    pairs = window_pairs(secs, 2)
    keys = {(a, b) for a, b, _ in pairs}
    assert ("d#0", "d#2") in keys and ("d#2", "d#0") in keys
    assert ("d#0", "d#3") not in keys  # distance 3 > window
    assert not any("e#" in a or "e#" in b for a, b in keys)  # never across documents
    assert len(pairs) == 2 * (2 + 2 + 1)


# ---------------------------------------------------------------- judgement + cache with a fake server


class FakeHTTP:
    def __init__(self, answer: dict | str):
        self.answer, self.calls = answer, 0

    def post(self, url, json):  # noqa: A002 - mirrors httpx signature
        self.calls += 1
        content = self.answer if isinstance(self.answer, str) else __import__("json").dumps(self.answer)

        class R:
            status_code = 200
            text = ""

            def json(self_inner):
                return chat_answer(content, reasoning="t", prompt_tokens=100, completion_tokens=20)

        return R()

    def close(self):
        pass


NODES = {
    "d": {"node_id": "d", "node_type": "Document", "doc_id": "d", "heading_path": ["Pods"], "text": "Pods"},
    "d#a": {
        "node_id": "d#a",
        "node_type": "Section",
        "doc_id": "d",
        "heading_path": ["Pods", "Use"],
        "text": "Set restartPolicy to OnFailure for batch Pods.",
    },
    "d#b": {"node_id": "d#b", "node_type": "Section", "doc_id": "d", "heading_path": ["Pods", "Policy"], "text": TEXT},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    cfg = load_config(REPO / "config" / "dev.yaml")
    cfg.paths.cache = tmp_path
    c = LLMClient(cfg)
    yield c
    c.close()


def run(client, answer):
    client.http = FakeHTTP(answer)
    prompt = load_prompt(REPO / "prompts", "depends_counterfactual_v1")
    return judge(client, prompt, NODES, "d#a", "d#b"), client.http


def test_yes_with_found_quotes_is_edge_and_cached(client):
    ans = {
        "depends": "yes",
        "reason": "r",
        "evidence_a": "Set restartPolicy to OnFailure",
        "evidence_b": "applies to all containers in the Pod",
    }
    j, http = run(client, ans)
    assert j.outcome == "edge" and not j.cache_hit and http.calls == 1
    j2, http2 = run(client, {"depends": "no"})  # same prompt -> served from cache, server not called
    assert j2.cache_hit and j2.outcome == "edge" and http2.calls == 0


def test_yes_with_invented_quote_is_not_edge(client):
    j, _ = run(
        client,
        {
            "depends": "yes",
            "reason": "r",
            "evidence_a": "Set restartPolicy to OnFailure",
            "evidence_b": "restartPolicy is always Never",
        },
    )
    assert j.outcome == "yes_evidence_missing"


def test_parse_error_and_unsure(client):
    j, _ = run(client, "I think yes")
    assert j.outcome == "parse_error"
    client.db.execute("DELETE FROM calls")
    j, _ = run(client, {"depends": "Unsure", "reason": "", "evidence_a": "", "evidence_b": ""})
    assert j.outcome == "unsure"
    assert failure_rates([j])["parse_error"] == 0


def test_prompt_has_no_unfilled_placeholders():
    p = load_prompt(REPO / "prompts", "depends_counterfactual_v1")
    text = p.user.substitute(
        title_a="t", heading_a="h", text_a="x", title_b="t", heading_b="h", text_b="y", matched_term_block=""
    )
    assert "${" not in text and json.loads('{"depends": "no"}')


def test_page_title_is_heading_not_whole_page():
    from depgraph.shared.depends import page_title

    nodes = {"d": {"heading_path": ["Pod Lifecycle"], "text": "Pod Lifecycle\n\n" + "very long page " * 500}}
    assert page_title(nodes, "d") == "Pod Lifecycle"
    assert page_title({}, "missing.md") == "missing.md"


def test_quote_found_through_underscore_emphasis_and_link_markup():
    assert quote_found("uses the foo flag here", "It uses the _foo_ flag here.")
    assert quote_found("see the Pod docs for details", "see the [Pod docs](pods.md) for details")
    assert quote_found("set restart_policy to Never", "Always set `restart_policy` to Never.")
    assert not quote_found("set restartpolicy to Never", "Always set restart_policy to Never.")

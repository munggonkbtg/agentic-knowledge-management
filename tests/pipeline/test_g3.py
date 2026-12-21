"""Unit tests for G3: evidence check, JSON parsing, window pairs, judgement outcomes, LLM cache."""

from __future__ import annotations

import json

import pytest

from conftest import REPO, ScriptedHTTP, chat_answer
from depgraph.clients.llm import LLMClient, load_prompt, parse_json_object, strip_thinking
from depgraph.pipeline.depends import failure_rates, judge, page_title, quote_found, window_pairs

TEXT = (
    "### Restart policy\n\nThe `restartPolicy` field applies to **all containers** in the Pod.\n"
    "Values: Always, OnFailure."
)


# ---------------------------------------------------------------- evidence


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("The restartPolicy field applies to all containers in the Pod", TEXT),  # markup dropped by the model
        ("The `restartPolicy` field applies to **all containers** in the Pod.", TEXT),
        ('"applies to all containers in the Pod."', TEXT),  # quote marks, trailing period
        ("...field applies to all containers...", TEXT),  # ellipses at the ends
        ("in the Pod. Values: Always", TEXT),  # crosses a line break
        ("uses the foo flag here", "It uses the _foo_ flag here."),  # underscore emphasis
        ("see the Pod docs for details", "see the [Pod docs](pods.md) for details"),  # link markup
        ("set restart_policy to Never", "Always set `restart_policy` to Never."),  # code span around a snake_case name
    ],
)
def test_quote_found_tolerates_markup_whitespace_and_trim(quote, text):
    assert quote_found(quote, text)


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("The restartPolicy field applies to every container in the Pod", TEXT),  # a word changed
        ("the restartpolicy field applies", TEXT),  # case changed
        ("Pod", TEXT),  # too short
        ("", TEXT),
        (None, TEXT),
        ("set restartpolicy to Never", "Always set restart_policy to Never."),  # an underscore in a name is not markup
    ],
)
def test_quote_not_found_when_changed_short_or_missing(quote, text):
    assert not quote_found(quote, text)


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


def test_window_pairs_skip_ancestors_and_short_sections():
    secs = [
        {"node_id": "d#a", "doc_id": "d", "order": 1, "parent_id": "d", "n_tokens": 50},
        {"node_id": "d#a/b", "doc_id": "d", "order": 2, "parent_id": "d#a", "n_tokens": 50},
        {"node_id": "d#a/b/c", "doc_id": "d", "order": 3, "parent_id": "d#a/b", "n_tokens": 50},
        {"node_id": "d#x", "doc_id": "d", "order": 4, "parent_id": "d", "n_tokens": 50},
        {"node_id": "d#h", "doc_id": "d", "order": 5, "parent_id": "d", "n_tokens": 3},  # heading only
    ]
    keys = {(a, b) for a, b, _ in window_pairs(secs, 5, min_tokens=20)}
    assert ("d#a/b/c", "d#a") not in keys and ("d#a/b", "d#a") not in keys  # ancestor at any depth
    assert ("d#a/b", "d#x") in keys and ("d#x", "d#a/b/c") in keys  # siblings and cousins stay
    assert not any("d#h" in p for p in keys)
    assert len(window_pairs(secs, 5)) == 2 * 7  # without min_tokens only the 3 nested pairs go


def _page(headings: list[str], n_tokens: int = 50) -> list[dict]:
    return [{"node_id": f"d#{i}", "doc_id": "d", "order": i, "parent_id": "d", "n_tokens": n_tokens,
             "heading_path": ["Page", h]} for i, h in enumerate(headings)]  # fmt: skip


def test_skip_headings_match_the_own_heading_ignoring_case_and_spaces():
    secs = _page(["Overview", "  WHAT'S NEXT ", "Details", "what's next?"])
    pairs = window_pairs(secs, 5, skip_headings=["What's next"])
    assert not any("d#1" in (a, b) for a, b, _ in pairs)  # trimmed, case ignored
    assert any("d#3" in (a, b) for a, b, _ in pairs)  # "what's next?" is another heading
    assert {d for a, b, d in pairs if (a, b) == ("d#0", "d#2")} == {2}  # a skipped section keeps its place


def test_skipped_pairs_are_counted_per_rule_and_the_old_stats_value_is_unchanged():
    from collections import Counter

    from depgraph.graph.stats import count_window_pairs

    secs = _page(["A", "Next", "B", "C"])
    secs[3]["n_tokens"] = 3
    secs[2]["parent_id"] = "d#0"  # nested under d#0
    counts: Counter[str] = Counter()
    pairs = window_pairs(secs, 5, min_tokens=20, skip_headings=["next"], skipped=counts)
    # 0-2 nested; every pair with d#3 short (checked before the heading); 0-1 and 1-2 have the heading "Next"
    assert pairs == [] and counts == {"nested": 2, "short": 6, "heading": 4}
    assert sum(counts.values()) + len(pairs) == 2 * count_window_pairs([4], 5)
    plain: Counter[str] = Counter()
    old = window_pairs(secs, 5, min_tokens=20, skipped=plain)
    assert plain["heading"] == 0 and plain["nested"] + plain["short"] == 2 * count_window_pairs([4], 5) - len(old)


def test_skip_headings_default_is_empty(cfg):
    assert cfg.depends.skip_headings == []


# ---------------------------------------------------------------- judgement + cache with a fake server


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
def client(cfg):
    c = LLMClient(cfg)
    yield c
    c.close()


def run(client, answer):
    content = answer if isinstance(answer, str) else json.dumps(answer)
    client.http = ScriptedHTTP(chat_answer(content, reasoning="t", prompt_tokens=100, completion_tokens=20))
    prompt = load_prompt(REPO / "prompts", "depends_counterfactual")
    return judge(client, prompt, NODES, "d#a", "d#b"), client.http


def test_yes_with_found_quotes_is_edge_and_cached(client):
    ans = {
        "depends": "yes",
        "reason": "r",
        "evidence_a": "Set restartPolicy to OnFailure",
        "evidence_b": "applies to all containers in the Pod",
    }
    j, http = run(client, ans)
    assert j.outcome == "edge" and not j.cache_hit and len(http.posts) == 1
    j2, http2 = run(client, {"depends": "no"})  # same prompt -> served from cache, server not called
    assert j2.cache_hit and j2.outcome == "edge" and not http2.posts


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
    p = load_prompt(REPO / "prompts", "depends_counterfactual")
    text = p.user.substitute(
        title_a="t", heading_a="h", text_a="x", title_b="t", heading_b="h", text_b="y", matched_term_block=""
    )
    assert "${" not in text


def test_page_title_is_heading_not_whole_page():
    nodes = {"d": {"heading_path": ["Pod Lifecycle"], "text": "Pod Lifecycle\n\n" + "very long page " * 500}}
    assert page_title(nodes, "d") == "Pod Lifecycle"
    assert page_title({}, "missing.md") == "missing.md"

"""C4: property tests of the text helpers the judge and the term matcher rest on."""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from depgraph.clients.llm import parse_json_object, strip_thinking
from depgraph.pipeline.depends import quote_found
from depgraph.pipeline.g4_depends_cross import clean_terms, normalise_term

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), max_size=60)
SAFE_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456789ภาษาไทยกขค", min_size=1, max_size=10)


@settings(max_examples=300, deadline=None, derandomize=True)
@given(st.dictionaries(st.sampled_from(["depends", "evidence_a", "evidence_b", "reason"]), TEXT, min_size=1),
       st.sampled_from(["{}", "```json\n{}\n```", "<think>maybe {{\"x\": 1}}</think>{}", "Answer: {}"]))  # fmt: skip
def test_parse_json_object_round_trips_the_answer(d, wrapper) -> None:  # type: ignore[no-untyped-def]
    assert parse_json_object(wrapper.replace("{}", json.dumps(d, ensure_ascii=False))) == d


def test_parse_json_object_takes_the_first_object_even_before_the_answer() -> None:
    """Docstring says "first balanced {...}": an example the model writes before its answer wins (design risk,
    matters only when the server puts reasoning in `content` without <think> tags)."""
    text = 'Like {"depends": "no"} in the instructions. Final: {"depends": "yes"}'
    assert parse_json_object(text) == {"depends": "no"}
    assert strip_thinking("<think>a</think>b<think>unclosed") == "b"


@settings(max_examples=300, deadline=None, derandomize=True)
@given(st.lists(SAFE_WORD, min_size=4, max_size=30), st.data())
def test_a_verbatim_quote_of_eight_or_more_characters_is_found(words, data) -> None:  # type: ignore[no-untyped-def]
    text = " ".join(words)
    i = data.draw(st.integers(0, len(words) - 1))
    j = data.draw(st.integers(i + 1, len(words)))
    quote = " ".join(words[i:j])
    assert quote_found(quote, text) == (len(quote.strip()) >= 8)


@settings(max_examples=200, deadline=None, derandomize=True)
@given(st.lists(TEXT, max_size=20), st.integers(1, 10))
def test_clean_terms_keeps_distinct_terms_up_to_the_limit(raw, limit) -> None:  # type: ignore[no-untyped-def]
    out = clean_terms(raw, limit)
    assert len(out) <= limit
    assert len({normalise_term(t) for t in out}) == len(out)


@pytest.mark.xfail(strict=True, reason="QA-017")
@pytest.mark.parametrize(("a", "b"), [("C++", "C#"), ("C#", "C"), (".NET", "net")])
def test_distinct_terms_do_not_normalise_to_the_same_form(a: str, b: str) -> None:
    assert normalise_term(a) != normalise_term(b)


@pytest.mark.parametrize(("a", "b"), [("ติด", "ตัด"), ("กิน", "กัน"), ("ที่", "ท")])
def test_distinct_thai_terms_stay_distinct(a: str, b: str) -> None:
    """QA-017, Thai part fixed: vowel and tone marks are kept."""
    assert normalise_term(a) != normalise_term(b)


def test_how_terms_collide_today() -> None:
    """Evidence for QA-017: an exact match scores 1.0, so these pairs become G4 candidates as if the same term."""
    assert normalise_term("C++") == normalise_term("C#") == normalise_term("C") == "c"
    assert normalise_term("การติดตั้ง") == "การติดตั้ง"  # Thai marks no longer become spaces

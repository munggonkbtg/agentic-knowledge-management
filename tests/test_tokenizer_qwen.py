"""The real embedding tokenizer (Qwen/Qwen3-Embedding-8B, tokenizer files only, never the weights; decision 86):
counts, offsets and token windows on English, Thai, mixed text and emoji. Skipped when the tokenizer is neither
cached nor downloadable."""

from __future__ import annotations

from pathlib import Path

import pytest

from depgraph.clients.embedding import _tokenizer, embedding_token_count, embedding_token_offsets
from depgraph.core.config import load_config
from depgraph.graph.passages import token_windows

EMB = load_config(
    Path(__file__).parents[1] / "config" / "run.yaml"
).embedding  # the pinned model and revision every config uses

TEXTS = {
    "english": "Pods are the smallest deployable units of computing that you can create and manage.",
    "thai": "พ็อดเป็นหน่วยที่เล็กที่สุดที่สร้างและจัดการได้ใน Kubernetes",
    "mixed": "Pod คือหน่วยที่เล็กที่สุด (smallest unit) ของ Kubernetes 👩‍👩‍👧 ok",
}


@pytest.fixture(scope="module", autouse=True)
def tokenizer():
    try:
        return _tokenizer(EMB.model, EMB.revision)
    except Exception as e:  # first use downloads tokenizer.json (~11 MB)
        pytest.skip(f"{EMB.model} tokenizer not available: {type(e).__name__}")


def test_embed_count_is_what_the_model_is_given(tokenizer):
    text = TEXTS["english"]
    ids = tokenizer(EMB.prefix + text)["input_ids"]
    # the appended token is <|endoftext|>, the one last-token pooling reads (tokenizer.eos_token is <|im_end|>)
    assert embedding_token_count(EMB, text) == len(ids) and ids[-1] == tokenizer.convert_tokens_to_ids("<|endoftext|>")
    raw = embedding_token_count(EMB, text, raw=True)
    assert raw == len(tokenizer(text, add_special_tokens=False)["input_ids"]) and raw < len(ids)


@pytest.mark.parametrize("name", list(TEXTS))
def test_offsets_slice_back_to_the_text(name):
    text = TEXTS[name]
    offsets = embedding_token_offsets(EMB, text)
    assert len(offsets) == embedding_token_count(EMB, text, raw=True)
    starts = sorted({a for a, _ in offsets})
    assert "".join(text[a:b] for a, b in zip(starts, [*starts[1:], len(text)], strict=True)) == text


def test_token_windows_on_long_thai_fit_the_budget_and_keep_every_character():
    text = TEXTS["thai"].replace(" ", "") * 40  # ~2,000 characters, no whitespace
    budget = 64

    def fits(t: str) -> bool:
        return embedding_token_count(EMB, t) <= budget

    windows = token_windows(text, embedding_token_offsets(EMB, text), fits)
    assert "".join(windows) == text and len(windows) > 1 and all(fits(w) for w in windows)


def test_special_token_text_in_content_is_one_special_token():
    """Documented behaviour (decision 86): the literal string is read as the special token, as the model sees it."""
    assert embedding_token_count(EMB, "a <|endoftext|> b", raw=True) == 4

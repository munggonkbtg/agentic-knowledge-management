"""Token counting with the embedding model's own tokenizer (tokenizer files only, no model weights)."""

from __future__ import annotations

from functools import lru_cache

# e5 expects a "query: " or "passage: " prefix; the exact choice is fixed in G2 after reading the
# model card. Both prefixes are 2-3 tokens, so the count over max_tokens barely depends on it.
E5_PREFIX = "query: "


@lru_cache(maxsize=2)
def _tokenizer(model: str):
    from transformers import AutoTokenizer  # imported lazily: slow import
    return AutoTokenizer.from_pretrained(model)


def embedding_token_count(model: str, text: str) -> int:
    """Number of tokens the embedding model sees, incl. prefix and special tokens, before truncation."""
    tok = _tokenizer(model)
    return len(tok(E5_PREFIX + text, add_special_tokens=True, truncation=False)["input_ids"])

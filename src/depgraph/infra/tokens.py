"""Token counting with the embedding model's own tokenizer (tokenizer files only, no model weights)."""

from __future__ import annotations

from functools import lru_cache

from depgraph.config import EmbeddingConfig


@lru_cache(maxsize=2)
def _tokenizer(model: str, revision: str | None):
    from transformers import AutoTokenizer  # imported lazily: slow import

    return AutoTokenizer.from_pretrained(model, revision=revision)


def embedding_token_count(emb: EmbeddingConfig, text: str) -> int:
    """Tokens the embedding model sees (prefix + text + special tokens), before truncation."""
    tok = _tokenizer(emb.model, emb.revision)
    return len(tok(emb.prefix + text, add_special_tokens=True, truncation=False)["input_ids"])

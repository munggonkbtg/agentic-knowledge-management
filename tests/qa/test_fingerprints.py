"""C1 / I14: every setting that changes a stage's output changes its resume fingerprint or cache key."""

from __future__ import annotations

import pytest

from depgraph.clients import embedding
from depgraph.pipeline import g2_related

SECTIONS = [{"node_id": "d#a", "content_hash": "1"}, {"node_id": "d#b", "content_hash": "2"}]
CHANGES = {"model": "other-model", "revision": "abc123", "dtype": "float16", "prefix": "query: ", "max_tokens": 256}


@pytest.mark.parametrize("field", sorted(CHANGES))
def test_g2_fingerprint_and_vector_key_follow_every_embedding_setting(make_config, field: str) -> None:  # type: ignore[no-untyped-def]
    a = make_config()
    b = make_config(embedding={**a.embedding.model_dump(), field: CHANGES[field]})
    assert g2_related._fingerprint(a, SECTIONS) != g2_related._fingerprint(b, SECTIONS)
    assert embedding.cache_key(a.embedding, "t") != embedding.cache_key(b.embedding, "t")


def test_g2_fingerprint_follows_section_text(make_config) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config()
    changed = [SECTIONS[0], {"node_id": "d#b", "content_hash": "3"}]
    assert g2_related._fingerprint(cfg, SECTIONS) != g2_related._fingerprint(cfg, changed)


def test_device_is_left_out_on_purpose(make_config) -> None:  # type: ignore[no-untyped-def]
    """Documented in embedding.py: vectors from cuda / cpu differ only in the last float32 digits. Recorded so a
    change of that decision shows up here."""
    a = make_config()
    b = make_config(embedding={**a.embedding.model_dump(), "device": "cpu"})
    assert g2_related._fingerprint(a, SECTIONS) == g2_related._fingerprint(b, SECTIONS)

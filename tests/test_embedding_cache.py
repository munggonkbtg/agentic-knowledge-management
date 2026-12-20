"""The embedding cache (upload plan phase 7): `embed_texts` reads and writes vectors in cache/embeddings.sqlite.

The model itself is replaced by a deterministic fake encoder that counts what it is asked to encode."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from depgraph.clients import embedding
from depgraph.clients.embedding import CACHE_FILE, cache_key, embed_texts
from depgraph.core.config import Config


class FakeEncoder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
        self.calls.append(list(texts))
        rows = []
        for t in texts:
            seed = int.from_bytes(cache_key(cfg.embedding, t)[:8].encode(), "little") % 2**32
            v = np.random.default_rng(seed).standard_normal(16).astype(np.float32)
            rows.append(v / np.linalg.norm(v))
        return np.stack(rows), {"device": "fake", "encode_seconds": 0.01}


@pytest.fixture
def enc(monkeypatch: pytest.MonkeyPatch) -> FakeEncoder:
    fake = FakeEncoder()
    monkeypatch.setattr(embedding, "_encode", fake)
    return fake


def test_cached_vectors_equal_a_fresh_encode(cfg: Config, enc: FakeEncoder, tmp_path: Path):
    texts = ["alpha", "beta", "gamma"]
    first, info = embed_texts(cfg, texts, tmp_path)
    assert info == {"device": "fake", "encode_seconds": 0.01, "texts": 3, "cached": 0, "embedded": 3}

    again, info = embed_texts(cfg, ["gamma", "delta", "alpha"], tmp_path)
    assert enc.calls == [texts, ["delta"]]  # only the new text was encoded
    assert info["cached"] == 2 and info["embedded"] == 1 and "device" in info
    fresh, _ = embed_texts(cfg, ["gamma", "delta", "alpha"], tmp_path / "empty")  # a cache that has nothing
    assert np.array_equal(again, fresh) and again.dtype == np.float32
    assert np.array_equal(again[0], first[2]) and np.array_equal(again[2], first[0])


def test_all_cached_never_loads_the_model(cfg: Config, enc: FakeEncoder, tmp_path: Path):
    embed_texts(cfg, ["a", "b"], tmp_path)
    vecs, info = embed_texts(cfg, ["b", "a", "b"], tmp_path)
    assert len(enc.calls) == 1 and vecs.shape == (3, 16)
    assert info == {"encode_seconds": 0.0, "texts": 3, "cached": 3, "embedded": 0}


def test_repeated_texts_are_encoded_once(cfg: Config, enc: FakeEncoder, tmp_path: Path):
    vecs, info = embed_texts(cfg, ["x", "x", "y"], tmp_path)
    assert enc.calls == [["x", "y"]] and np.array_equal(vecs[0], vecs[1])
    assert info["embedded"] == 3 and info["cached"] == 0  # per text asked for, not per distinct text


@pytest.mark.parametrize(
    "change",
    [
        {"model": "Qwen/Qwen3-Embedding-0.6B"},
        {"revision": "0000000000000000000000000000000000000000"},
        {"prefix": "passage: "},
        {"max_tokens": 256},
        {"dtype": "float32"},
    ],
)
def test_another_model_revision_prefix_or_length_does_not_reuse(
    make_config: Callable[..., Config], enc: FakeEncoder, tmp_path: Path, change: dict[str, Any]
):
    embed_texts(make_config(), ["same text"], tmp_path)
    other = make_config(embedding=change)
    _, info = embed_texts(other, ["same text"], tmp_path)
    assert info["embedded"] == 1 and len(enc.calls) == 2


def test_device_and_batch_size_are_not_in_the_key(make_config: Callable[..., Config], enc: FakeEncoder, tmp_path: Path):
    embed_texts(make_config(), ["same text"], tmp_path)
    _, info = embed_texts(make_config(embedding={"device": "cpu", "batch_size": 64}), ["same text"], tmp_path)
    assert info["cached"] == 1 and len(enc.calls) == 1


def test_default_folder_is_paths_cache_and_empty_input(cfg: Config, enc: FakeEncoder):
    vecs, info = embed_texts(cfg, [])
    assert vecs.shape == (0, 0) and info["texts"] == 0 and enc.calls == []
    embed_texts(cfg, ["z"])
    assert (cfg.paths.cache / CACHE_FILE).exists()


def test_a_damaged_row_is_encoded_again(cfg: Config, enc: FakeEncoder, tmp_path: Path):
    import sqlite3

    embed_texts(cfg, ["q"], tmp_path)
    db = sqlite3.connect(tmp_path / CACHE_FILE)
    db.execute("UPDATE vectors SET vec = ?", (b"\x00" * 8,))  # 2 floats where 16 are expected
    db.commit()
    db.close()
    _, info = embed_texts(cfg, ["q"], tmp_path)
    assert info["embedded"] == 1 and len(enc.calls) == 2


def test_a_tokenizer_that_cannot_load_stops_with_a_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline without a cached tokenizer: a STOP setup error (exit code 2), not a traceback (decision 87)."""
    transformers = pytest.importorskip("transformers")
    from depgraph.core.errors import SetupError

    def offline(*args: Any, **kwargs: Any) -> None:
        raise OSError("We couldn't connect to 'https://huggingface.co'\nmore detail")

    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", offline)
    embedding._tokenizer.cache_clear()
    try:
        with pytest.raises(
            SetupError, match=r"^STOP: cannot load the x/y@r tokenizer \(OSError: We couldn't connect"
        ) as e:
            embedding._tokenizer("x/y", "r")
        assert isinstance(e.value.__cause__, OSError)  # kept for --debug
    finally:
        embedding._tokenizer.cache_clear()

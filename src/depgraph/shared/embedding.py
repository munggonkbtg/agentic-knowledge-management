"""e5 section / term embeddings (sentence-transformers), the cosine helpers built on them and e5 token counts.

torch and sentence-transformers are the optional `embed` extra: they are imported only inside `embed_texts`, so
every other stage runs without them. The model is loaded per call and freed afterwards (decision #31: the LLM and
e5 never hold the GPU at the same time).

Every vector is cached in `<paths.cache>/embeddings.sqlite` (upload plan phase 7), keyed by sha256 of the model,
revision, prefix, max_tokens and the text: an unchanged section or term is never encoded again, and a call whose
texts are all cached does not load the model at all. The device and batch size are not in the key; vectors from a
different device or batch can differ from a fresh encode in the last float32 digits only.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.core.config import Config, EmbeddingConfig
from depgraph.core.errors import DepgraphError
from depgraph.core.layout import RunLayout


def normalise_rows(emb: np.ndarray) -> np.ndarray:
    """float64 copy of `emb` with every row scaled to unit length."""
    x = emb.astype(np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x


def cosine_matrix(emb: np.ndarray) -> np.ndarray:
    """Cosine of every pair. Rows are re-normalised so the result does not depend on the encoder's flag."""
    x = normalise_rows(emb)
    return x @ x.T


def load_section_embeddings(layout: RunLayout, section_ids: Iterable[str] = ()) -> tuple[dict[str, int], np.ndarray]:
    """G2's section embeddings: (row index by node_id, unit-length float64 matrix). Stops if G2 has not run, or has
    no vector for one of `section_ids` (G1 ran again since).
    shortcut: a section whose text changed but whose id did not keeps its old vector; G2's fingerprint would catch it"""
    emb_path, ids_path = layout.embeddings, layout.embedding_ids
    if not (emb_path.exists() and ids_path.exists()):
        raise DepgraphError("STOP: embeddings.npy not found; run g2 first")
    node_ids = json.loads(ids_path.read_text(encoding="utf-8"))["node_ids"]
    row = {nid: i for i, nid in enumerate(node_ids)}
    missing = sorted(set(section_ids) - set(row))
    if missing:
        raise DepgraphError(f"STOP: {len(missing)} sections have no G2 vector (e.g. {missing[0]}); run g2 again")
    return row, normalise_rows(np.load(emb_path))


CACHE_FILE = "embeddings.sqlite"
CACHE_SCHEMA = "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)"


def cache_key(emb: EmbeddingConfig, text: str) -> str:
    """sha256 over everything that defines the vector: model, revision, prefix, max_tokens and the text."""
    payload = json.dumps([emb.model, emb.revision, emb.prefix, emb.max_tokens, text], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cache_get(db: sqlite3.Connection, keys: list[str]) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for i in range(0, len(keys), 500):  # SQLite's variable limit
        chunk = keys[i : i + 500]
        rows = db.execute(f"SELECT key, dim, vec FROM vectors WHERE key IN ({','.join('?' * len(chunk))})", chunk)
        for key, dim, vec in rows:
            v = np.frombuffer(vec, dtype=np.float32)
            if v.shape == (dim,):
                out[key] = v
    return out


def embed_texts(cfg: Config, texts: list[str], cache_dir: Path | None = None) -> tuple[np.ndarray, dict[str, Any]]:
    """Vectors of `texts` (prefix added, L2-normalised, float32), from the cache where it has them, else from e5.

    Returns (one row per text, info): info has `texts`, `cached`, `embedded`, `encode_seconds` and, when the model
    was loaded, its device and timings. `cache_dir` defaults to `paths.cache`."""
    folder = cache_dir if cache_dir is not None else cfg.paths.cache
    folder.mkdir(parents=True, exist_ok=True)
    keys = [cache_key(cfg.embedding, t) for t in texts]
    db = sqlite3.connect(folder / CACHE_FILE)
    try:
        db.execute(CACHE_SCHEMA)
        found = _cache_get(db, list(dict.fromkeys(keys)))
        missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in found}  # one encode per distinct text
        info: dict[str, Any] = {"encode_seconds": 0.0}
        if missing:
            vecs, info = _encode(cfg, list(missing.values()))
            new = dict(zip(missing, vecs, strict=True))
            db.executemany(
                "INSERT OR REPLACE INTO vectors (key, dim, vec) VALUES (?, ?, ?)",
                [(k, int(v.shape[0]), v.astype(np.float32).tobytes()) for k, v in new.items()],
            )
            db.commit()
            found.update(new)
    finally:
        db.close()
    out = np.stack([found[k] for k in keys]).astype(np.float32) if keys else np.zeros((0, 0), dtype=np.float32)
    n_new = sum(1 for k in keys if k in missing)
    return out, {**info, "texts": len(texts), "cached": len(texts) - n_new, "embedded": n_new}


def _encode(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """Encode `texts` with the configured e5 model and free it afterwards.

    `embedding.device` is passed through unchanged (cuda / mps / cpu); only CUDA needs its cache emptied."""
    import torch
    from sentence_transformers import SentenceTransformer

    emb = cfg.embedding
    t0 = time.perf_counter()
    model = SentenceTransformer(emb.model, revision=emb.revision, device=emb.device)
    model.max_seq_length = emb.max_tokens  # model card: inputs are truncated at 512 tokens
    load_s = time.perf_counter() - t0
    t1 = time.perf_counter()
    vecs = model.encode(
        [emb.prefix + t for t in texts],
        batch_size=emb.batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    encode_s = time.perf_counter() - t1
    info: dict[str, Any] = {
        "device": str(model.device),
        "load_seconds": round(load_s, 2),
        "encode_seconds": round(encode_s, 2),
        "max_seq_length": model.max_seq_length,
        "dim": int(vecs.shape[1]),
        "torch": torch.__version__,
    }
    on_cuda = emb.device.startswith("cuda") and torch.cuda.is_available()
    if on_cuda:
        info["gpu_peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    del model  # free GPU memory before anything else runs
    if on_cuda:
        torch.cuda.empty_cache()
    return vecs.astype(np.float32), info


# ---------------------------------------------------------------- token counting
# Token counting with the embedding model's own tokenizer (tokenizer files only, no model weights).


@lru_cache(maxsize=2)
def _tokenizer(model: str, revision: str | None) -> Any:  # transformers ships no type information
    from transformers import AutoTokenizer  # imported lazily: slow import

    return AutoTokenizer.from_pretrained(model, revision=revision)


def embedding_token_count(emb: EmbeddingConfig, text: str) -> int:
    """Tokens the embedding model sees (prefix + text + special tokens), before truncation."""
    tok = _tokenizer(emb.model, emb.revision)
    return len(tok(emb.prefix + text, add_special_tokens=True, truncation=False)["input_ids"])

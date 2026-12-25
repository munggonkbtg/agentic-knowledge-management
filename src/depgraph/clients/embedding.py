"""Section / term embeddings, the cosine helpers built on them and the embedding model's token counts.

`embedding.provider` chooses where vectors come from: `local` (sentence-transformers, any model it loads) or `openai`
(POST `<embedding.base_url>/embeddings`: OpenAI, vLLM, TEI, Ollama's /v1). Another API shape needs one more
`_encode_*` function and a branch in `_encode`.

torch and sentence-transformers are the optional `embed` extra: they are imported only inside `embed_texts`, so
every other stage runs without them. The model is loaded per call and freed afterwards (the LLM and
the embedding model never hold the GPU at the same time). Device and dtype come from config / EMBEDDING_* variables,
so the same code runs on any machine.

Every vector is cached in `<paths.cache>/embeddings.sqlite` (upload plan phase 7), keyed by sha256 of the model,
revision, dtype, prefix, max_tokens and the text: an unchanged section or term is never encoded again, and a call whose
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

import httpx
import numpy as np

from depgraph.core.config import Config, EmbeddingConfig, embedding_api_key
from depgraph.core.errors import DepgraphError, SetupError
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


# what defines a vector besides its text: stored in embeddings_ids.json, compared before stored and fresh vectors mix
VECTOR_KEYS = ("model", "revision", "dtype", "prefix", "max_tokens")


def check_same_model(ids_doc: dict[str, Any], emb: EmbeddingConfig) -> None:
    """Stop when embeddings_ids.json was written for another model, revision, dtype, prefix or max_tokens: its
    vectors and freshly encoded ones would not be comparable. A file without `model` (no record) is accepted."""
    if "model" not in ids_doc:
        return
    differ = [k for k in VECTOR_KEYS if ids_doc.get(k) != getattr(emb, k)]
    if differ:
        diff = "; ".join(f"{k} {ids_doc.get(k)!r} there, {getattr(emb, k)!r} in the config" for k in differ)
        raise DepgraphError(f"STOP: embeddings.npy was built with other model settings ({diff}); run g2 again")


def load_section_embeddings(
    layout: RunLayout, section_ids: Iterable[str] = (), emb: EmbeddingConfig | None = None
) -> tuple[dict[str, int], np.ndarray]:
    """G2's section embeddings: (row index by node_id, unit-length float64 matrix). Stops if G2 has not run, has
    no vector for one of `section_ids` (G1 ran again since) or, given `emb`, was built with another model setting.
    shortcut: a section whose text changed but whose id did not keeps its old vector; G2's fingerprint would catch it"""
    emb_path, ids_path = layout.embeddings, layout.embedding_ids
    if not (emb_path.exists() and ids_path.exists()):
        raise DepgraphError("STOP: embeddings.npy not found; run g2 first")
    ids_doc = json.loads(ids_path.read_text(encoding="utf-8"))
    if emb is not None:
        check_same_model(ids_doc, emb)
    node_ids = ids_doc["node_ids"]
    row = {nid: i for i, nid in enumerate(node_ids)}
    missing = sorted(set(section_ids) - set(row))
    if missing:
        raise DepgraphError(f"STOP: {len(missing)} sections have no G2 vector (e.g. {missing[0]}); run g2 again")
    return row, normalise_rows(np.load(emb_path))


CACHE_FILE = "embeddings.sqlite"
CACHE_SCHEMA = "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)"


def cache_key(emb: EmbeddingConfig, text: str) -> str:
    """sha256 over everything that defines the vector: model, revision, dtype, prefix, max_tokens and the text.
    A provider other than `local` is added, so an API model never reuses a local model's vectors; `local` keeps the
    key it always had."""
    parts = [emb.model, emb.revision, emb.dtype, emb.prefix, emb.max_tokens, text]
    if emb.provider != "local":
        parts.append(emb.provider)
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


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
    """Vectors of `texts` (prefix added, L2-normalised, float32), from the cache where it has them, else from the model.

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
        todo = list(missing.items())
        _held["keep"] = True  # one model load for all the chunks
        # saved chunk by chunk: a run that fails late (GPU memory, a rate limit) starts again from where it stopped
        for i in range(0, len(todo), SAVE_EVERY):
            chunk = todo[i : i + SAVE_EVERY]
            vecs, part = _encode(cfg, [t for _, t in chunk])
            new = dict(zip((k for k, _ in chunk), vecs, strict=True))
            db.executemany(
                "INSERT OR REPLACE INTO vectors (key, dim, vec) VALUES (?, ?, ?)",
                [(k, int(v.shape[0]), v.astype(np.float32).tobytes()) for k, v in new.items()],
            )
            db.commit()
            found.update(new)
            seconds = info["encode_seconds"] + part.get("encode_seconds", 0.0)
            loaded = {k: v for k, v in info.items() if k == "load_seconds"}  # of the first chunk: the one model load
            info = {**part, **loaded, "encode_seconds": round(seconds, 2)}
    finally:
        _release_model()
        db.close()
    out = np.stack([found[k] for k in keys]).astype(np.float32) if keys else np.zeros((0, 0), dtype=np.float32)
    n_new = sum(1 for k in keys if k in missing)
    return out, {**info, "texts": len(texts), "cached": len(texts) - n_new, "embedded": n_new}


SAVE_EVERY = 256  # texts encoded between two commits to the cache
_held: dict[str, Any] = {}  # `keep` while embed_texts encodes chunk after chunk, and the local `model` it loaded


def _release_model() -> None:
    model = _held.pop("model", None)
    _held.clear()
    if model is not None and model.device.type == "cuda":
        import torch

        del model
        torch.cuda.empty_cache()


def _encode(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """Encode `texts` with the configured embedding model and free it afterwards (embed_texts keeps it loaded
    between its chunks, and frees it at the end).

    `embedding.device` is passed through unchanged (cuda / mps / cpu, None = auto); only CUDA empties its cache."""
    if cfg.embedding.provider == "openai":
        return _encode_api(cfg, texts)
    import torch
    from sentence_transformers import SentenceTransformer

    emb = cfg.embedding
    t0 = time.perf_counter()
    model = _held.get("model")
    if model is None:
        model = SentenceTransformer(
            emb.model, revision=emb.revision, device=emb.device, model_kwargs={"dtype": emb.dtype}
        )
    model.max_seq_length = emb.max_tokens  # longer inputs are truncated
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
        "dtype": str(next(model.parameters()).dtype),
        "torch": torch.__version__,
    }
    on_cuda = model.device.type == "cuda"
    if on_cuda:
        info["gpu_peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    if "keep" in _held:
        _held["model"] = model
        return vecs.astype(np.float32), info
    del model  # free GPU memory before anything else runs
    if on_cuda:
        torch.cuda.empty_cache()
    return vecs.astype(np.float32), info


def _encode_api(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """Encode `texts` through an OpenAI-compatible `/embeddings` endpoint, `batch_size` texts per request.

    The server truncates (or rejects) inputs longer than its own limit; `embedding.max_tokens` is not sent.
    shortcut: no retry or pacing, a failed request stops the stage; add them if a hosted API rate-limits G2"""
    emb = cfg.embedding
    key = embedding_api_key(cfg.config_file)
    t0 = time.perf_counter()
    rows: list[list[float]] = []
    try:
        with httpx.Client(timeout=600, headers={"Authorization": f"Bearer {key}"} if key else {}) as http:
            for i in range(0, len(texts), emb.batch_size):
                batch = [emb.prefix + t for t in texts[i : i + emb.batch_size]]
                r = http.post(f"{emb.base_url}/embeddings", json={"model": emb.model, "input": batch})
                r.raise_for_status()
                data = sorted(r.json()["data"], key=lambda d: d["index"])
                if len(data) != len(batch):
                    raise ValueError(f"{len(data)} vectors for {len(batch)} texts")
                rows += [d["embedding"] for d in data]
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as e:  # never the key: only the type and the status
        status = f" HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else ""
        raise SetupError(
            f"STOP: embedding request to {emb.base_url}/embeddings failed ({type(e).__name__}{status}); "
            "check EMBEDDING_BASE_URL, EMBEDDING_MODEL and EMBEDDING_API_KEY"
        ) from None
    vecs = normalise_rows(np.asarray(rows, dtype=np.float32)).astype(np.float32)
    return vecs, {
        "device": f"api:{emb.base_url}",
        "encode_seconds": round(time.perf_counter() - t0, 2),
        "dim": int(vecs.shape[1]),
    }


# ---------------------------------------------------------------- token counting
# The embedding model's own tokenizer is the only token count in the project: tokenizer files only, no
# model weights. A literal special-token string in content (e.g. "<|endoftext|>") counts as that special token, as the
# model sees it.


@lru_cache(maxsize=2)
def _tokenizer(model: str, revision: str | None) -> Any:  # transformers ships no type information
    from transformers import AutoTokenizer  # imported lazily: slow import

    try:
        return AutoTokenizer.from_pretrained(model, revision=revision)
    except (OSError, ValueError) as e:  # offline without a cached copy, unknown model or revision
        first_line = str(e).partition("\n")[0]
        raise SetupError(
            f"STOP: cannot load the {model}@{revision} tokenizer ({type(e).__name__}: {first_line}); "
            "connect once to download it (~11 MB) or set HF_HOME to a cache that has it"
        ) from e


def _emb_tokenizer(emb: EmbeddingConfig) -> Any:
    """`embedding.tokenizer` when set (an API model has no Hugging Face repo of its own), else the model's own."""
    return _tokenizer(emb.tokenizer, None) if emb.tokenizer else _tokenizer(emb.model, emb.revision)


def embedding_token_count(emb: EmbeddingConfig, text: str, raw: bool = False) -> int:
    """Tokens the embedding model sees (prefix + text + special tokens), before truncation: `n_tokens_embed`.
    `raw`: the text alone, no prefix and no special tokens: `n_tokens`."""
    tok = _emb_tokenizer(emb)
    if raw:
        return len(tok(text, add_special_tokens=False, truncation=False)["input_ids"])
    return len(tok(emb.prefix + text, add_special_tokens=True, truncation=False)["input_ids"])


def embedding_token_offsets(emb: EmbeddingConfig, text: str) -> list[tuple[int, int]]:
    """(start, end) character offsets of each token of `text` alone; a character split over several byte-level
    tokens gives overlapping offsets, so callers cut only at token starts."""
    tok = _emb_tokenizer(emb)
    enc = tok(text, add_special_tokens=False, truncation=False, return_offsets_mapping=True)
    return [(int(a), int(b)) for a, b in enc["offset_mapping"]]

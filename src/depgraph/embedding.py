"""e5 section / term embeddings (sentence-transformers), the cosine helpers built on them and e5 token counts.

torch and sentence-transformers are the optional `embed` extra: they are imported only inside `embed_texts`, so
every other stage runs without them. The model is loaded per call and freed afterwards (decision #31: the LLM and
e5 never hold the GPU at the same time).
"""

from __future__ import annotations

import json
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.config import Config, EmbeddingConfig
from depgraph.errors import DepgraphError

EMBEDDINGS_FILE = "embeddings.npy"
EMBEDDING_IDS_FILE = "embeddings_ids.json"


def normalise_rows(emb: np.ndarray) -> np.ndarray:
    """float64 copy of `emb` with every row scaled to unit length."""
    x = emb.astype(np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x


def cosine_matrix(emb: np.ndarray) -> np.ndarray:
    """Cosine of every pair. Rows are re-normalised so the result does not depend on the encoder's flag."""
    x = normalise_rows(emb)
    return x @ x.T


def load_section_embeddings(out_dir: Path) -> tuple[dict[str, int], np.ndarray]:
    """G2's section embeddings: (row index by node_id, unit-length float64 matrix). Stops if G2 has not run."""
    emb_path, ids_path = out_dir / EMBEDDINGS_FILE, out_dir / EMBEDDING_IDS_FILE
    if not (emb_path.exists() and ids_path.exists()):
        raise DepgraphError("STOP: embeddings.npy not found; run g2 first")
    node_ids = json.loads(ids_path.read_text(encoding="utf-8"))["node_ids"]
    return {nid: i for i, nid in enumerate(node_ids)}, normalise_rows(np.load(emb_path))


def embed_texts(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """Encode `texts` with the configured e5 model (prefix added, L2-normalised, float32) and free it afterwards.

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

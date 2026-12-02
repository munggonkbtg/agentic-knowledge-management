"""G2: embed every Section with e5 and build RELATED edges.

Input:  output/<run_id>/nodes.jsonl (from G1).
Output: output/<run_id>/embeddings.npy        float32 [n_sections, dim], L2-normalised, rows in node_id order
        output/<run_id>/embeddings_ids.json   node_id per row + model / revision / prefix / fingerprint
        output/<run_id>/edges_related.jsonl   one undirected edge per kept pair
        output/<run_id>/review/related_sample.csv  pairs per band for a human to judge
        output/<run_id>/stats/g2_related.json

A pair is kept if its cosine >= min(related.thresholds) OR one endpoint has the other among its
max(related.top_k) nearest neighbours (decision 2026-12-01, docs/decisions.md #19). Each edge carries
`cosine`, `rank_source` and `rank_target` (rank of each endpoint in the other's neighbour list, 1 = nearest),
so every criterion (cosine:t, top_k:k union, mutual top_k:k) can be filtered at use.
"""

from __future__ import annotations

import csv
import json
import random
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.config import Config
from depgraph.core.hashing import sha256_text
from depgraph.core.schemas import Edge, edge_id
from depgraph.infra.jsonl import read_jsonl, write_json, write_jsonl
from depgraph.infra.runinfo import now_utc, record_stage
from depgraph.pipeline.g0_corpus import quantiles

G2_VERSION = "g2-v2"
COSINE_DECIMALS = 6

Pair = dict[str, Any]  # {"source", "target", "cosine", "rank_source", "rank_target"}


# ---------------------------------------------------------------- pure helpers (unit-tested)


def cosine_matrix(emb: np.ndarray) -> np.ndarray:
    """Cosine of every pair. Rows are re-normalised so the result does not depend on the encoder's flag."""
    x = emb.astype(np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x @ x.T


def neighbour_ranks(ids: list[str], sims: np.ndarray, k: int) -> dict[tuple[int, int], int]:
    """{(i, j): rank of j among i's neighbours} for the k nearest; ties broken by node_id. Self excluded."""
    order_key = np.array(ids)
    out: dict[tuple[int, int], int] = {}
    for i in range(len(ids)):
        others = [j for j in range(len(ids)) if j != i]
        # sort by cosine desc, then node_id asc: deterministic
        others.sort(key=lambda j: (-round(float(sims[i, j]), COSINE_DECIMALS), order_key[j]))
        for r, j in enumerate(others[:k], 1):
            out[(i, j)] = r
    return out


def select_pairs(ids: list[str], sims: np.ndarray, min_cosine: float, max_k: int) -> list[Pair]:
    """Pairs with cosine >= min_cosine or within max_k neighbours of either endpoint; source < target."""
    ranks = neighbour_ranks(ids, sims, max_k)
    keep: set[tuple[int, int]] = {(min(i, j), max(i, j)) for i, j in ranks}
    iu, ju = np.triu_indices(len(ids), k=1)
    hi = sims[iu, ju] >= min_cosine
    keep |= set(zip(iu[hi].tolist(), ju[hi].tolist()))
    out: list[Pair] = []
    for i, j in keep:
        a, b = (i, j) if ids[i] < ids[j] else (j, i)
        out.append(
            {
                "source": ids[a],
                "target": ids[b],
                "cosine": round(float(sims[a, b]), COSINE_DECIMALS),
                # rank of target in source's list, and of source in target's list (None = beyond max_k)
                "rank_source": ranks.get((a, b)),
                "rank_target": ranks.get((b, a)),
            }
        )
    return sorted(out, key=lambda p: (p["source"], p["target"]))


def _min_rank(p: Pair) -> int | None:
    rs = [r for r in (p["rank_source"], p["rank_target"]) if r is not None]
    return min(rs) if rs else None


def criteria(cfg_thresholds: list[float], cfg_top_k: list[int]) -> dict[str, Callable[[Pair], bool]]:
    """Every selection rule the researcher can choose from, by name (also the load_criterion syntax)."""
    out: dict[str, Callable[[Pair], bool]] = {}
    for t in sorted(cfg_thresholds):
        out[f"cosine:{t:.2f}"] = lambda p, t=t: p["cosine"] >= t
    for k in sorted(cfg_top_k):
        out[f"top_k:{k}"] = lambda p, k=k: (_min_rank(p) or k + 1) <= k
        out[f"mutual_top_k:{k}"] = lambda p, k=k: (p["rank_source"] or k + 1) <= k and (p["rank_target"] or k + 1) <= k
    return out


def criterion_stats(
    pairs: list[Pair], doc_of: dict[str, str], rules: dict[str, Callable[[Pair], bool]]
) -> dict[str, Any]:
    n = len(doc_of)
    out: dict[str, Any] = {}
    for name, rule in rules.items():
        sel = [p for p in pairs if rule(p)]
        deg: Counter[str] = Counter()
        for p in sel:
            deg[p["source"]] += 1
            deg[p["target"]] += 1
        degrees = [deg.get(x, 0) for x in doc_of]
        cross = sum(doc_of[p["source"]] != doc_of[p["target"]] for p in sel)
        out[name] = {
            "edges": len(sel),
            "cross_document": cross,
            "within_document": len(sel) - cross,
            "edges_per_node_mean": round(2 * len(sel) / n, 3) if n else 0.0,
            "degree": quantiles(degrees),
            "nodes_without_edge": sum(d == 0 for d in degrees),
        }
    return out


def cosine_histogram(values: np.ndarray, step: float) -> dict[str, int]:
    edges = np.round(np.arange(-1.0, 1.0 + step / 2, step), 4)
    counts, _ = np.histogram(values, bins=edges)
    return {f"[{lo:.2f},{hi:.2f})": int(c) for lo, hi, c in zip(edges[:-1], edges[1:], counts) if c}


def review_bands(thresholds: list[float], top_k: list[int]) -> list[tuple[str, Callable[[Pair], bool]]]:
    """Disjoint bands: cosine [t_i, t_{i+1}) (last [t_max, 1]) and neighbour rank (k_{i-1}, k_i]."""
    bands: list[tuple[str, Callable[[Pair], bool]]] = []
    ts = sorted(thresholds)
    for i, lo in enumerate(ts):
        hi = ts[i + 1] if i + 1 < len(ts) else None
        label = f"cosine [{lo:.2f},{hi:.2f})" if hi is not None else f"cosine [{lo:.2f},1.00]"
        bands.append((label, lambda p, lo=lo, hi=hi: p["cosine"] >= lo and (hi is None or p["cosine"] < hi)))
    prev = 0
    for k in sorted(top_k):
        bands.append(
            (f"rank {prev + 1}-{k}", lambda p, lo=prev, hi=k: (r := _min_rank(p)) is not None and lo < r <= hi)
        )
        prev = k
    return bands


def sample_bands(
    pairs: list[Pair], thresholds: list[float], top_k: list[int], k: int, seed: int
) -> list[dict[str, Any]]:
    """k pairs per band, seeded per band label, independent of input order."""
    rows = []
    for label, rule in review_bands(thresholds, top_k):
        band = sorted((p for p in pairs if rule(p)), key=lambda p: (p["source"], p["target"]))
        rng = random.Random(f"{seed}|related|{label}")
        for p in sorted(rng.sample(band, min(k, len(band))), key=lambda p: (-p["cosine"], p["source"])):
            rows.append({"band": label, **p})
    return rows


# ---------------------------------------------------------------- embedding (GPU / MPS)


def embed_texts(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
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
    info = {
        "device": str(model.device),
        "load_seconds": round(load_s, 2),
        "encode_seconds": round(encode_s, 2),
        "max_seq_length": model.max_seq_length,
        "dim": int(vecs.shape[1]),
        "torch": torch.__version__,
    }
    if emb.device.startswith("cuda") and torch.cuda.is_available():
        info["gpu_peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    del model  # free GPU memory before anything else runs
    if emb.device.startswith("cuda") and torch.cuda.is_available():
        torch.cuda.empty_cache()
    return vecs.astype(np.float32), info


# ---------------------------------------------------------------- stage


def _fingerprint(cfg: Config, sections: list[dict]) -> str:
    parts = {
        "version": G2_VERSION,
        "model": cfg.embedding.model,
        "revision": cfg.embedding.revision,
        "prefix": cfg.embedding.prefix,
        "max_tokens": cfg.embedding.max_tokens,
        "sections": [(s["node_id"], s["content_hash"]) for s in sections],
    }
    return sha256_text(json.dumps(parts, sort_keys=True))


def _write_sample(path: Path, rows: list[dict], nodes: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [
        "pair_id",
        "band",
        "cosine",
        "rank_source",
        "rank_target",
        "same_document",
        "source",
        "source_heading",
        "source_text",
        "target",
        "target_heading",
        "target_text",
        "label",
        "note",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM so Excel reads UTF-8 correctly
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for i, r in enumerate(rows, 1):
            a, b = nodes[r["source"]], nodes[r["target"]]
            w.writerow(
                {
                    "pair_id": f"rel-{i:03d}",
                    "band": r["band"],
                    "cosine": r["cosine"],
                    "rank_source": r["rank_source"],
                    "rank_target": r["rank_target"],
                    "same_document": a["doc_id"] == b["doc_id"],
                    "source": r["source"],
                    "source_heading": " > ".join(a["heading_path"]),
                    "source_text": a["text"],
                    "target": r["target"],
                    "target_heading": " > ".join(b["heading_path"]),
                    "target_text": b["text"],
                    "label": "",
                    "note": "",
                }
            )


def run_g2(cfg: Config, force: bool = False) -> dict[str, Any]:
    out = cfg.out_dir
    nodes_path = out / "nodes.jsonl"
    if not nodes_path.exists():
        raise SystemExit("STOP: nodes.jsonl not found; run g1 first")
    nodes = {n["node_id"]: n for n in read_jsonl(nodes_path)}
    sections = sorted((n for n in nodes.values() if n["node_type"] == "Section"), key=lambda n: n["node_id"])
    ids = [s["node_id"] for s in sections]
    fp = _fingerprint(cfg, sections)

    emb_path, ids_path = out / "embeddings.npy", out / "embeddings_ids.json"
    embed_info: dict[str, Any]
    if (
        not force
        and emb_path.exists()
        and ids_path.exists()
        and json.loads(ids_path.read_text(encoding="utf-8")).get("fingerprint") == fp
    ):
        vecs = np.load(emb_path)
        embed_info = {"skipped": "embeddings already match nodes; use --force to re-embed"}
    else:
        vecs, embed_info = embed_texts(cfg, [s["text"] for s in sections])
        np.save(emb_path, vecs)
        write_json(
            ids_path,
            {
                "fingerprint": fp,
                "model": cfg.embedding.model,
                "revision": cfg.embedding.revision,
                "prefix": cfg.embedding.prefix,
                "max_tokens": cfg.embedding.max_tokens,
                "normalized": True,
                "node_ids": ids,
            },
        )

    sims = cosine_matrix(vecs)
    upper = sims[np.triu_indices(len(ids), k=1)]
    rel = cfg.related
    pairs = select_pairs(ids, sims, min(rel.thresholds), max(rel.top_k))
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}

    edges = [
        Edge(
            edge_id=edge_id("RELATED", p["source"], p["target"]),
            edge_type="RELATED",
            source=p["source"],
            target=p["target"],
            cross_document=doc_of[p["source"]] != doc_of[p["target"]],
            directed=False,
            method="e5_cosine_topk",
            run_id=cfg.run_id,
            attrs={
                "cosine": p["cosine"],
                "rank_source": p["rank_source"],
                "rank_target": p["rank_target"],
                "directed": False,
            },
        )
        for p in pairs
    ]
    n_edges = write_jsonl(out / "edges_related.jsonl", edges, Edge, "edge_id")

    rules = criteria(rel.thresholds, rel.top_k)
    if rel.load_criterion is not None and rel.load_criterion not in rules:
        raise SystemExit(f"STOP: related.load_criterion {rel.load_criterion!r} not one of {sorted(rules)}")
    sample = sample_bands(pairs, rel.thresholds, rel.top_k, rel.sample_per_band, cfg.seed)
    _write_sample(out / "review" / "related_sample.csv", sample, nodes)

    stats = {
        "stage": "G2",
        "run_id": cfg.run_id,
        "created_at": now_utc(),
        "fingerprint": fp,
        "measured": "all values are counted from the data; nothing is estimated",
        "embedding": {
            "model": cfg.embedding.model,
            "revision": cfg.embedding.revision,
            "prefix": cfg.embedding.prefix,
            "max_tokens": cfg.embedding.max_tokens,
            **embed_info,
        },
        "sections": len(ids),
        "sections_truncated_for_embedding": sum(bool(s["truncated_for_embedding"]) for s in sections),
        "pairs_total": int(upper.size),
        "cosine_all_pairs": {
            "quantiles": {
                k: round(float(v), 4)
                for k, v in zip(
                    ["min", "p10", "p25", "p50", "p75", "p90", "p99", "max"],
                    np.quantile(upper, [0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1]),
                )
            }
            if upper.size
            else {},
            "mean": round(float(upper.mean()), 4) if upper.size else None,
            "histogram": cosine_histogram(upper, rel.histogram_step),
            "pairs_at_or_above_0.99": int((upper >= 0.99).sum()),
        },
        "kept_rule": f"cosine >= {min(rel.thresholds):.2f} or top_k <= {max(rel.top_k)}",
        "criteria": criterion_stats(pairs, doc_of, rules),
        "files": {"edges_related.jsonl": n_edges, "review/related_sample.csv": len(sample)},
        "sample_per_band": dict(Counter(r["band"] for r in sample)),
        "load_criterion": rel.load_criterion,
    }
    write_json(out / "stats" / "g2_related.json", stats)
    record_stage(cfg, "g2", {"fingerprint": fp, "files": stats["files"]})
    return stats

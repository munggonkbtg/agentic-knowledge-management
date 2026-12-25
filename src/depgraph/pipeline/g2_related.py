"""G2: embed every Section with the embedding model and build RELATED edges.

Input:  output/<run_id>/nodes.jsonl (from G1).
Output: output/<run_id>/embeddings.npy        float32 [n_sections, dim], L2-normalised, rows in node_id order
        output/<run_id>/embeddings_ids.json   node_id per row + model / revision / prefix / fingerprint
        output/<run_id>/edges_related.jsonl   one undirected edge per kept pair
        output/<run_id>/review/related_sample.csv  pairs per band for a human to judge
        output/<run_id>/stats/g2_related.json

A pair is kept if its cosine >= min(related.thresholds) OR one endpoint has the other among its
max(related.top_k) nearest neighbours, overall or among sections of other documents. Each edge
carries `cosine`, `rank_source` / `rank_target` (rank of each endpoint in the other's neighbour list, 1 = nearest)
and `cross_rank_source` / `cross_rank_target` (the same among other documents' sections; None within a document),
so every criterion (cosine:t, top_k:k, mutual_top_k:k, cross_top_k:k, top_k:k+cosine:t) can be filtered at use.
Sections under `related.min_tokens` (a heading alone) are left out of the pairs, but every section is embedded.
"""

from __future__ import annotations

import csv
import json
import logging
import random
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.clients.embedding import cosine_matrix, embed_texts
from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError
from depgraph.core.files import replace_file, sha256_by_name, sha256_file, sha256_text, write_json, write_jsonl
from depgraph.core.runrecord import record_stage
from depgraph.graph.related import Pair, Rule, check_load_criterion, criteria, min_rank
from depgraph.graph.schemas import Edge, edge_id
from depgraph.graph.stats import quantiles
from depgraph.pipeline.common import MEASURED_DATA, load_nodes, sections_of, stats_header

log = logging.getLogger("depgraph")

G2_VERSION = "g2-v3"  # v3: stats name the sections cut off at embedding.max_tokens
COSINE_DECIMALS = 6


# ---------------------------------------------------------------- pure helpers (unit-tested)


def neighbour_ranks(
    ids: list[str], sims: np.ndarray, k: int, groups: list[str] | None = None
) -> dict[tuple[int, int], int]:
    """{(i, j): rank of j among i's neighbours} for the k nearest; ties broken by node_id. Self excluded.

    With `groups` (a document id per row), only neighbours in another group are ranked."""
    id_rank = np.argsort(np.argsort(np.array(ids)))  # each id's place in sorted order: the tie-break
    group = np.array(groups) if groups is not None else None
    out: dict[tuple[int, int], int] = {}
    for i in range(len(ids)):
        # sort by cosine desc, then node_id asc: deterministic
        order = np.lexsort((id_rank, -np.round(sims[i], COSINE_DECIMALS)))
        order = order[order != i] if group is None else order[group[order] != group[i]]
        for r, j in enumerate(order[:k].tolist(), 1):
            out[(i, j)] = r
    return out


def select_pairs(
    ids: list[str], sims: np.ndarray, min_cosine: float, max_k: int, groups: list[str] | None = None
) -> list[Pair]:
    """Pairs with cosine >= min_cosine or within max_k neighbours of either endpoint (overall, or among other
    groups when `groups` is given); source < target."""
    ranks = neighbour_ranks(ids, sims, max_k)
    cross = neighbour_ranks(ids, sims, max_k, groups) if groups is not None else {}
    keep: set[tuple[int, int]] = {(min(i, j), max(i, j)) for i, j in (*ranks, *cross)}
    keep |= {(i, j) for i, j in np.argwhere(np.triu(sims >= min_cosine, k=1)).tolist()}  # no n*n index arrays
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
                "cross_rank_source": cross.get((a, b)),
                "cross_rank_target": cross.get((b, a)),
            }
        )
    return sorted(out, key=lambda p: (p["source"], p["target"]))


def criterion_stats(pairs: list[Pair], doc_of: dict[str, str], rules: dict[str, Rule]) -> dict[str, Any]:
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
    # clip: a duplicate pair can come out at 1.0000000000000002, past the last bin
    counts, _ = np.histogram(np.clip(values, -1.0, 1.0), bins=edges)
    return {f"[{lo:.2f},{hi:.2f})": int(c) for lo, hi, c in zip(edges[:-1], edges[1:], counts, strict=True) if c}


def _cosine_band(lo: float, hi: float | None) -> Rule:
    return lambda p: p["cosine"] >= lo and (hi is None or p["cosine"] < hi)


def _rank_band(lo: int, hi: int) -> Rule:
    return lambda p: (r := min_rank(p)) is not None and lo < r <= hi


def review_bands(thresholds: list[float], top_k: list[int]) -> list[tuple[str, Rule]]:
    """Disjoint bands: cosine [t_i, t_{i+1}) (last [t_max, 1]) and neighbour rank (k_{i-1}, k_i]."""
    bands: list[tuple[str, Rule]] = []
    ts = sorted(thresholds)
    for i, lo in enumerate(ts):
        hi = ts[i + 1] if i + 1 < len(ts) else None
        label = f"cosine [{lo:.2f},{hi:.2f})" if hi is not None else f"cosine [{lo:.2f},1.00]"
        bands.append((label, _cosine_band(lo, hi)))
    prev = 0
    for k in sorted(top_k):
        bands.append((f"rank {prev + 1}-{k}", _rank_band(prev, k)))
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


# ---------------------------------------------------------------- stage


def _fingerprint(cfg: Config, sections: list[dict]) -> str:
    parts = {
        "version": G2_VERSION,
        "model": cfg.embedding.model,
        "revision": cfg.embedding.revision,
        "dtype": cfg.embedding.dtype,
        "prefix": cfg.embedding.prefix,
        "max_tokens": cfg.embedding.max_tokens,
        # as in the cache key; added only when not local, so the fingerprints of earlier runs stay as they are
        **({"provider": cfg.embedding.provider} if cfg.embedding.provider != "local" else {}),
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


def _embeddings(cfg: Config, sections: list[dict], fp: str, force: bool) -> tuple[np.ndarray, dict[str, Any]]:
    """Section vectors: reused from embeddings.npy when embeddings_ids.json has the same fingerprint, else the model."""
    emb_path, ids_path = cfg.layout.embeddings, cfg.layout.embedding_ids
    if (
        not force
        and emb_path.exists()
        and ids_path.exists()
        and (ids := json.loads(ids_path.read_text(encoding="utf-8"))).get("fingerprint") == fp
        and ids.get("sha256") in (None, sha256_file(emb_path))  # None: written before the hash was kept
    ):
        return np.load(emb_path), {"skipped": "embeddings already match nodes; use --force to re-embed"}
    vecs, embed_info = embed_texts(cfg, [s["text"] for s in sections])
    tmp = emb_path.with_name(emb_path.name + ".tmp")  # an interrupted save must not leave a half file to skip to
    with tmp.open("wb") as f:
        np.save(f, vecs)
    replace_file(tmp, emb_path)
    write_json(
        ids_path,
        {
            "fingerprint": fp,
            "sha256": sha256_file(emb_path),
            "model": cfg.embedding.model,
            "revision": cfg.embedding.revision,
            "dtype": cfg.embedding.dtype,
            "prefix": cfg.embedding.prefix,
            "max_tokens": cfg.embedding.max_tokens,
            "normalized": True,
            "node_ids": [s["node_id"] for s in sections],
        },
    )
    return vecs, embed_info


def _related_edge(p: dict[str, Any], doc_of: dict[str, str], run_id: str) -> Edge:
    return Edge(
        edge_id=edge_id("RELATED", p["source"], p["target"]),
        edge_type="RELATED",
        source=p["source"],
        target=p["target"],
        cross_document=doc_of[p["source"]] != doc_of[p["target"]],
        directed=False,
        method="embedding_cosine_topk",
        run_id=run_id,
        attrs={
            "cosine": p["cosine"],
            "rank_source": p["rank_source"],
            "rank_target": p["rank_target"],
            "cross_rank_source": p.get("cross_rank_source"),  # absent in pairs built without groups
            "cross_rank_target": p.get("cross_rank_target"),
            "directed": False,
        },
    )


def _cosine_summary(upper: np.ndarray, histogram_step: float) -> dict[str, Any]:
    """Quantiles, mean, histogram and near-duplicate count of the cosine over all section pairs."""
    names = ["min", "p10", "p25", "p50", "p75", "p90", "p99", "max"]
    qs = np.quantile(upper, [0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1]) if upper.size else []
    return {
        "quantiles": {k: round(float(v), 4) for k, v in zip(names, qs, strict=True)} if upper.size else {},
        "mean": round(float(upper.mean()), 4) if upper.size else None,
        "histogram": cosine_histogram(upper, histogram_step),
        "pairs_at_or_above_0.99": int((upper >= 0.99).sum()),
    }


def run_g2(cfg: Config, force: bool = False) -> dict[str, Any]:
    lay = cfg.layout
    rules = criteria(cfg.related.thresholds, cfg.related.top_k)
    if problem := check_load_criterion(cfg.related.load_criterion, rules):  # before embedding and before any write
        raise DepgraphError(problem)
    read = sha256_by_name(lay.root, [lay.nodes])
    nodes = load_nodes(cfg)
    sections = sections_of(nodes)
    ids = [s["node_id"] for s in sections]
    fp = _fingerprint(cfg, sections)
    vecs, embed_info = _embeddings(cfg, sections, fp, force)
    truncated = [[s["node_id"], s.get("n_tokens_embed")] for s in sections if s["truncated_for_embedding"]]
    if truncated:
        log.warning(
            "G2: %d sections are longer than embedding.max_tokens=%d; their ends are not embedded "
            "(stats: truncated_sections)",
            len(truncated),
            cfg.embedding.max_tokens,
        )

    sims = cosine_matrix(vecs)
    upper = sims[np.triu_indices(len(ids), k=1)]
    rel = cfg.related
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    keep = [i for i, s in enumerate(sections) if s.get("n_tokens", 0) >= rel.min_tokens]
    pairs = select_pairs(
        [ids[i] for i in keep],
        sims[np.ix_(keep, keep)],
        min(rel.thresholds),
        max(rel.top_k),
        [sections[i]["doc_id"] for i in keep],
    )
    edges = [_related_edge(p, doc_of, cfg.run_id) for p in pairs]
    n_edges = write_jsonl(lay.edges_related, edges, Edge, "edge_id")

    sample = sample_bands(pairs, rel.thresholds, rel.top_k, rel.sample_per_band, cfg.seed)
    _write_sample(lay.related_sample, sample, nodes)

    stats = {
        **stats_header(cfg, "G2", MEASURED_DATA, fingerprint=fp),
        "embedding": {
            "model": cfg.embedding.model,
            "revision": cfg.embedding.revision,
            "prefix": cfg.embedding.prefix,
            "max_tokens": cfg.embedding.max_tokens,
            **embed_info,
        },
        "sections": len(ids),
        "sections_truncated_for_embedding": len(truncated),
        "truncated_sections": truncated,  # (node_id, n_tokens_embed): the encoder drops tokens past max_tokens
        "pairs_total": int(upper.size),
        "cosine_all_pairs": _cosine_summary(upper, rel.histogram_step),
        "kept_rule": f"cosine >= {min(rel.thresholds):.2f} or (cross_)top_k <= {max(rel.top_k)}",
        "min_tokens": rel.min_tokens,
        "sections_without_pairs_too_short": [s["node_id"] for s in sections if s.get("n_tokens", 0) < rel.min_tokens],
        "criteria": criterion_stats(pairs, doc_of, rules),
        "files": {lay.rel(lay.edges_related): n_edges, lay.rel(lay.related_sample): len(sample)},
        "inputs_sha256": read,
        "outputs_sha256": sha256_by_name(lay.root, [lay.embeddings, lay.embedding_ids, lay.edges_related]),
        "sample_per_band": dict(Counter(r["band"] for r in sample)),
        "load_criterion": rel.load_criterion,
    }
    write_json(lay.stats("g2_related"), stats)
    record_stage(cfg, "g2", {"fingerprint": fp, "files": stats["files"]})
    return stats

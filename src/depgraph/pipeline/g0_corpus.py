"""G0: dataset checksum vs MANIFEST, section / token statistics, environment checks.

Output: output/<run_id>/stats/g0_corpus.json. The CLI stops (exit code 2) when a checksum does not match.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from depgraph.config import Config
from depgraph.infra.dataset import load_corpus, manifest_check
from depgraph.infra.envcheck import check_neo4j, check_ollama, check_tokenizer
from depgraph.infra.jsonl import write_json
from depgraph.infra.runinfo import now_utc, record_stage

HIST_BINS = [0, 20, 50, 100, 200, 512, 1024, 2048]


def quantiles(xs: list[int]) -> dict[str, float]:
    if not xs:
        return {}
    s = sorted(xs)

    def q(p: float) -> float:
        k = (len(s) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)

    return {
        "n": len(s),
        "min": s[0],
        "p10": q(0.1),
        "p25": q(0.25),
        "p50": q(0.5),
        "p75": q(0.75),
        "p90": q(0.9),
        "p99": q(0.99),
        "max": s[-1],
        "mean": round(sum(s) / len(s), 1),
    }


def histogram(xs: list[int], bins: list[int] = HIST_BINS) -> dict[str, int]:
    out: dict[str, int] = {}
    edges: list[int | None] = [*bins, None]
    for lo, hi in zip(edges[:-1], edges[1:]):
        label = f"{lo}-{hi - 1}" if hi is not None else f">={lo}"
        out[label] = sum(1 for x in xs if x >= lo and (hi is None or x < hi))
    return out


def window_pairs(sizes: list[int], window: int) -> int:
    """Undirected within-document section pairs at most `window` positions apart (the G3 pairs)."""
    return sum(min(window, n - 1 - i) for n in sizes for i in range(n))


def run_g0(cfg: Config, check_env: bool = True) -> dict[str, Any]:
    checks = manifest_check(cfg)
    checksum_ok = all(v["match"] for v in checks.values())

    corpus = load_corpus(cfg)
    sections = sorted(
        (u for u in corpus.units.values() if u["unit_type"] == "section" and u["doc_id"] in corpus.scope_doc_set),
        key=lambda u: u["unit_id"],
    )
    toks = [u["n_tokens"] for u in sections]
    by_doc: dict[str, int] = defaultdict(int)
    for u in sections:
        by_doc[u["doc_id"]] += 1
    sizes = list(by_doc.values())
    g3_pairs = window_pairs(sizes, cfg.depends.window)

    stats: dict[str, Any] = {
        "stage": "G0",
        "run_id": cfg.run_id,
        "created_at": now_utc(),
        "measured": "all values are counted from the data; nothing is estimated",
        "checksum": {"ok": checksum_ok, "files": checks},
        "scope": {
            "doc_prefix": cfg.scope.doc_prefix,
            "limit_docs": cfg.scope.limit_docs,
            "n_documents": len(corpus.scope_docs),
            "doc_ids": corpus.scope_docs,
        },
        "sections": {
            "n_sections": len(sections),
            "per_document": quantiles(sizes),
            "tokens_o200k": {
                "quantiles": quantiles(toks),
                "histogram": histogram(toks),
                f"n_over_{cfg.embedding.max_tokens}": sum(t > cfg.embedding.max_tokens for t in toks),
                "n_under_20": sum(t < 20 for t in toks),
                "total": sum(toks),
                "note": "dataset n_tokens (tiktoken o200k_base)",
            },
        },
        "pair_counts": {
            "g3_window": cfg.depends.window,
            "g3_undirected_pairs": g3_pairs,
            "g3_directed_llm_calls": 2 * g3_pairs,
            "cross_document_ordered_pairs_all": len(sections) ** 2 - sum(n * n for n in sizes),
        },
    }

    if check_env:
        tok = check_tokenizer(cfg)
        if tok["ok"]:
            from depgraph.infra.tokens import embedding_token_count

            e5 = [embedding_token_count(cfg.embedding, u["text"]) for u in sections]
            stats["sections"]["tokens_embedding"] = {
                "model": cfg.embedding.model,
                "quantiles": quantiles(e5),
                "histogram": histogram(e5),
                f"n_over_{cfg.embedding.max_tokens}": sum(t > cfg.embedding.max_tokens for t in e5),
                "note": f"embedding tokenizer, incl. prefix {cfg.embedding.prefix!r} and special tokens",
            }
        stats["environment"] = {"ollama": check_ollama(cfg), "embedding_tokenizer": tok, "neo4j": check_neo4j(cfg)}

    write_json(cfg.out_dir / "stats" / "g0_corpus.json", stats)
    neo = stats.get("environment", {}).get("neo4j", {})
    record_stage(
        cfg, "g0", {"checksum_ok": checksum_ok, "neo4j_server": neo.get("components") if neo.get("ok") else None}
    )
    return stats

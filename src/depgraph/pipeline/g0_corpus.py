"""G0: dataset checksum vs MANIFEST, section / token statistics, environment checks.

Output: output/<run_id>/stats/g0_corpus.json. The CLI stops (exit code 2) when a checksum does not match.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from depgraph.config import Config
from depgraph.core.stats import count_window_pairs, cross_document_ordered_pairs, histogram, quantiles
from depgraph.infra.dataset import load_corpus, manifest_check
from depgraph.infra.envcheck import check_neo4j, check_ollama, check_tokenizer
from depgraph.infra.jsonl import write_json
from depgraph.infra.runinfo import now_utc, record_stage

SHORT_SECTION_TOKENS = 20  # reported as n_under_20: title-only sections (cf. model_check.min_tokens, #39)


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
    g3_pairs = count_window_pairs(sizes, cfg.depends.window)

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
                f"n_under_{SHORT_SECTION_TOKENS}": sum(t < SHORT_SECTION_TOKENS for t in toks),
                "total": sum(toks),
                "note": "dataset n_tokens (tiktoken o200k_base)",
            },
        },
        "pair_counts": {
            "g3_window": cfg.depends.window,
            "g3_undirected_pairs": g3_pairs,
            "g3_directed_llm_calls": 2 * g3_pairs,
            "cross_document_ordered_pairs_all": cross_document_ordered_pairs(sizes),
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

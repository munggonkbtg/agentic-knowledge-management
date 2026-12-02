"""G0: ingest the dataset into this run's corpus, section / token statistics, environment checks.

Ingest reads `dataset.root` (raw markdown, read-only) and writes output/<run_id>/corpus/ (pipeline/ingest.py);
every later stage reads only that corpus. Output: output/<run_id>/stats/g0_corpus.json. The CLI stops (exit code 2)
when the dataset folder cannot be ingested or the holdout file is missing.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from depgraph.config import Config
from depgraph.core.stats import count_window_pairs, cross_document_ordered_pairs, histogram, quantiles
from depgraph.infra.corpus import load_corpus
from depgraph.infra.envcheck import check_neo4j, check_ollama, check_tokenizer
from depgraph.infra.jsonl import write_json
from depgraph.infra.runinfo import now_utc, record_stage

SHORT_SECTION_TOKENS = 20  # reported as n_under_20: title-only sections (cf. model_check.min_tokens, #39)


def run_g0(cfg: Config, check_env: bool = True) -> dict[str, Any]:
    from depgraph.pipeline.ingest import run_ingest

    ingest = run_ingest(cfg.dataset.root, cfg.corpus_dir)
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
        "ingest": {k: ingest[k] for k in ("dataset", "dialect", "fingerprint", "files", "units", "edges")},
        "holdout": {"file": str(cfg.dataset.holdout) if cfg.dataset.holdout else None, "links": len(corpus.masks)},
        "scope": {
            **cfg.scope.model_dump(),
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
                "note": "corpus n_tokens (tiktoken, dataset.yaml tokenizer; o200k_base by default)",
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
        cfg,
        "g0",
        {"corpus_fingerprint": ingest["fingerprint"], "neo4j_server": neo.get("components") if neo.get("ok") else None},
    )
    return stats

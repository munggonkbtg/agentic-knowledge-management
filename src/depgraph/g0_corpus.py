"""G0: ingest the dataset into this run's corpus, section / token statistics, environment checks.

Ingest reads `dataset.root` (raw markdown, read-only) and writes output/<run_id>/corpus/ (ingest/);
every later stage reads only that corpus. Output: output/<run_id>/stats/g0_corpus.json. The CLI stops (exit code 2)
when the dataset folder cannot be ingested or the holdout file is missing.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from depgraph.core.config import Config
from depgraph.shared.common import MEASURED_DATA, stats_header
from depgraph.shared.envcheck import check_llm, check_neo4j, check_tokenizer
from depgraph.shared.files import write_json
from depgraph.shared.ingest.corpus import load_corpus
from depgraph.shared.runrecord import record_stage, rel_path
from depgraph.shared.stats import count_window_pairs, cross_document_ordered_pairs, histogram, quantiles

SHORT_SECTION_TOKENS = 20  # reported as n_under_20: title-only sections (#39)


def token_stats(cfg: Config, texts: list[str]) -> dict[str, Any]:
    """Section sizes with the embedding tokenizer (decision 86): `n_tokens` the text alone, `n_tokens_embed` what G2
    encodes; only the latter is compared with `embedding.max_tokens`."""
    from depgraph.shared.embedding import embedding_token_count

    raw = [embedding_token_count(cfg.embedding, t, raw=True) for t in texts]
    emb = [embedding_token_count(cfg.embedding, t) for t in texts]
    return {
        "model": cfg.embedding.model,
        "n_tokens": {
            "quantiles": quantiles(raw),
            "histogram": histogram(raw),
            f"n_under_{SHORT_SECTION_TOKENS}": sum(t < SHORT_SECTION_TOKENS for t in raw),
            "total": sum(raw),
        },
        "n_tokens_embed": {
            "quantiles": quantiles(emb),
            "histogram": histogram(emb),
            f"n_over_{cfg.embedding.max_tokens}": sum(t > cfg.embedding.max_tokens for t in emb),
        },
        "note": "before held-out links are masked (G1 counts the masked text and flags truncation); "
        f"n_tokens_embed includes the prefix {cfg.embedding.prefix!r} and special tokens",
    }


def run_g0(cfg: Config, check_env: bool = True) -> dict[str, Any]:
    from depgraph.shared.ingest import run_ingest

    ingest = run_ingest(cfg.dataset.root, cfg.corpus_dir)
    corpus = load_corpus(cfg)
    sections = sorted(
        (u for u in corpus.units.values() if u["unit_type"] == "section" and u["doc_id"] in corpus.scope_doc_set),
        key=lambda u: u["unit_id"],
    )
    by_doc: dict[str, int] = defaultdict(int)
    for u in sections:
        by_doc[u["doc_id"]] += 1
    sizes = list(by_doc.values())
    g3_pairs = count_window_pairs(sizes, cfg.depends.window)

    stats: dict[str, Any] = {
        **stats_header(cfg, "G0", MEASURED_DATA),
        "ingest": {
            **{k: ingest[k] for k in ("dataset", "dialect", "dialect_hint", "fingerprint", "files", "units", "edges")},
            # site hosts and path prefixes the link rules learned from this corpus (decision 118)
            "links_learned": {k: v for k, v in ingest["links"].items() if k.startswith("learned_")},
        },
        "holdout": {"file": rel_path(cfg.dataset.holdout), "links": len(corpus.masks)},  # relative: decision 113
        "scope": {
            **cfg.scope.model_dump(),
            "n_documents": len(corpus.scope_docs),
            "doc_ids": corpus.scope_docs,
        },
        "sections": {
            "n_sections": len(sections),
            "per_document": quantiles(sizes),
            "tokens": None,  # filled below when the embedding tokenizer loads; never estimated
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
            stats["sections"]["tokens"] = token_stats(cfg, [u["text"] for u in sections])
        stats["environment"] = {"llm": check_llm(cfg), "embedding_tokenizer": tok, "neo4j": check_neo4j(cfg)}

    write_json(cfg.layout.stats("g0_corpus"), stats)
    neo = stats.get("environment", {}).get("neo4j", {})
    record_stage(
        cfg,
        "g0",
        {"corpus_fingerprint": ingest["fingerprint"], "neo4j_server": neo.get("components") if neo.get("ok") else None},
    )
    return stats

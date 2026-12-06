"""G4: DEPENDS across documents.

1. def-use extraction: the LLM reads each section once -> what it defines / uses without defining.
2. Two indexes (defined terms, used terms).
3. Matching: a section that uses term X <-> sections in OTHER documents that define X, by exact match after
   normalisation and by e5 similarity of the terms (cosine >= depends.term_match_min_cosine).
4. Keep depends.candidates_per_section best definers per section.
5. Counterfactual test only in the direction user -> definer, with the same code evidence check as G3.

Memory: e5 is freed before the LLM runs again. The LLM server is not asked to unload (decision 59): if it shares the
GPU with e5, stop it during the term embeddings or set embedding.device to cpu.

Outputs (output/<run_id>/): def_use.jsonl, candidates.jsonl, edges_depends_cross.jsonl, depends_cross_unsure.jsonl,
depends_cross_judgements.jsonl, stats/g4_depends_cross.json, runs/<run_id>/stats_g4.json.
Exit code 3: stop rule in the first calls. Exit code 4: post-G4 checkpoint (< 0.1 cross edges per section).
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

import numpy as np

from depgraph.config import Config
from depgraph.core.schemas import Edge, edge_id
from depgraph.core.stats import cross_document_ordered_pairs, timing_stats
from depgraph.core.terms import (
    Candidate,
    build_index,
    clean_terms,
    match_candidates,
    nearest_defined,
    normalise_term,
    unique_terms,
)
from depgraph.errors import StopRuleError
from depgraph.infra.embedding import embed_texts, load_section_embeddings
from depgraph.infra.jsonl import write_jsonl
from depgraph.infra.llm import LLMClient, load_prompt
from depgraph.infra.runinfo import record_stage
from depgraph.pipeline.common import (
    MEASURED_RUN,
    load_nodes,
    progress,
    sections_of,
    stats_header,
    stop_check_at,
    stop_rule_hit,
    write_stage_stats,
)
from depgraph.pipeline.depends import (
    DEF_USE_PROMPT,
    PROMPT_NAME,
    Judgement,
    call_stats,
    failure_rates,
    judge,
    page_title,
)

CHECKPOINT_MIN_EDGES_PER_SECTION = 0.1  # post-G4 checkpoint from the plan (exit code 4 below it)


# ---------------------------------------------------------------- step 1: def-use


def extract_def_use(
    cfg: Config, client: LLMClient, nodes: dict[str, dict], sections: list[dict]
) -> tuple[list[dict], dict[str, Any] | None, dict[str, Any]]:
    prompt = load_prompt(cfg.paths.prompts, DEF_USE_PROMPT)
    limit = cfg.depends.max_terms
    rows: list[dict] = []
    t0 = time.perf_counter()
    hits = parse_fail = 0
    tokens_in = tokens_out = 0
    secs: list[float] = []
    stopped: dict[str, Any] | None = None
    n_check = stop_check_at(len(sections), cfg)
    for k, s in enumerate(sections, 1):
        res = client.call(
            prompt, title=page_title(nodes, s["doc_id"]), heading=" > ".join(s["heading_path"]), text=s["text"]
        )
        p = res.parsed
        d = p if isinstance(p, dict) else {}
        ok = isinstance(d.get("defines"), list) and isinstance(d.get("uses"), list)
        parse_fail += not ok
        hits += res.cache_hit
        tokens_in += res.prompt_tokens or 0
        tokens_out += res.completion_tokens or 0
        if res.seconds is not None:
            secs.append(res.seconds)
        defines = clean_terms(d.get("defines") if ok else None, limit)
        def_norm = {normalise_term(t) for t in defines}
        uses = [t for t in clean_terms(d.get("uses") if ok else None, limit) if normalise_term(t) not in def_norm]
        rows.append(
            {
                "node_id": s["node_id"],
                "defines": defines,
                "uses": uses,
                "llm_call_id": res.key,
                "parse_ok": ok,
                "prompt": prompt.version,
            }
        )
        progress("g4:def_use", k, len(sections), t0)
        if k == n_check and parse_fail / n_check > cfg.depends.stop_max_rate:
            stopped = {
                "step": "def_use",
                "after_calls": n_check,
                "parse_error": parse_fail,
                "parse_error_rate": round(parse_fail / n_check, 4),
                "limit": cfg.depends.stop_max_rate,
            }
            break
    stats = {
        "calls": len(rows),
        "cache_hits": hits,
        "new_calls": len(rows) - hits,
        "parse_error": parse_fail,
        "parse_error_rate": round(parse_fail / len(rows), 4) if rows else 0.0,
        "prompt_tokens": tokens_in,
        "completion_tokens": tokens_out,
        **timing_stats(secs),
        "sections_with_defines": sum(bool(r["defines"]) for r in rows),
        "sections_with_uses": sum(bool(r["uses"]) for r in rows),
        "defines_per_section_mean": round(sum(len(r["defines"]) for r in rows) / len(rows), 2) if rows else 0,
        "uses_per_section_mean": round(sum(len(r["uses"]) for r in rows) / len(rows), 2) if rows else 0,
        "prompt": prompt.version,
    }
    return rows, stopped, stats


# ---------------------------------------------------------------- step 3: term similarity with e5


def term_similarity(cfg: Config, used: list[str], defined: list[str]) -> tuple[dict, dict[str, Any]]:
    if not used or not defined:
        return {}, {"used_terms": len(used), "defined_terms": len(defined), "skipped": "no terms"}
    vecs, info = embed_texts(cfg, used + defined)
    u, d = vecs[: len(used)].astype(np.float64), vecs[len(used) :].astype(np.float64)
    sims = u @ d.T
    near = nearest_defined(
        used,
        defined,
        sims,
        cfg.depends.term_match_min_cosine,
        {t: i for i, t in enumerate(used)},
        {t: i for i, t in enumerate(defined)},
    )
    off = sims[np.array([[a != b for b in defined] for a in used])] if used and defined else np.array([])
    q = np.quantile(off, [0, 0.5, 0.9, 0.99, 1]).round(4).tolist() if off.size else []
    return near, {
        "used_terms": len(used),
        "defined_terms": len(defined),
        "encode_seconds": info["encode_seconds"],
        "min_cosine": cfg.depends.term_match_min_cosine,
        "term_cosine_quantiles_min_p50_p90_p99_max": q,
        "used_terms_with_embedding_match": len(near),
    }


# ---------------------------------------------------------------- stage


def to_edge(j: Judgement, c: Candidate, run_id: str) -> Edge:
    return Edge(
        edge_id=edge_id("DEPENDS", j.source, j.target),
        edge_type="DEPENDS",
        source=j.source,
        target=j.target,
        cross_document=True,
        directed=True,
        method="def_use+counterfactual",
        run_id=run_id,
        attrs={
            "evidence_source": j.evidence_a,
            "evidence_target": j.evidence_b,
            "reason": j.reason,
            "matched_term": c.matched_term,
            "defined_term": c.defined_term,
            "match": c.match,
            "match_score": c.score,
            "llm_call_id": j.llm_call_id,
            "prompt": PROMPT_NAME,
        },
    )


def _finish(cfg: Config, stats: dict[str, Any], t_start: float, code: int | None) -> dict[str, Any]:
    """Write the stats and run record; raise StopRuleError for code 3 (first-calls rule) or 4 (post-G4 checkpoint)."""
    stats["wall_seconds"] = round(time.perf_counter() - t_start, 1)
    write_stage_stats(cfg, "g4_depends_cross", "stats_g4", stats)
    record_stage(cfg, "g4", {"edges": stats.get("edges"), "stopped": stats.get("stopped")})
    if code is not None:
        reason = (
            f"post-G4 checkpoint: fewer than {CHECKPOINT_MIN_EDGES_PER_SECTION} cross-document DEPENDS per section"
            if code == 4
            else "parse failures or missing evidence over the limit in the first calls"
        )
        raise StopRuleError(f"STOP: {reason}; see {cfg.out_dir / 'stats' / 'g4_depends_cross.json'}", code)
    return stats


def _candidate_phase(
    cfg: Config, def_use: dict[str, dict], doc_of: dict[str, str], n_sections: int
) -> tuple[list[Candidate], dict[str, Any]]:
    """Steps 2-4: term indexes, matching (e5 on terms), capped candidates. Writes candidates.jsonl.

    Returns the candidates and the stats keys term_matching, index, candidates (in that order)."""
    out = cfg.out_dir
    stats: dict[str, Any] = {}
    used, defined = unique_terms(def_use, "uses"), unique_terms(def_use, "defines")
    near, stats["term_matching"] = term_similarity(cfg, used, defined)
    # section embeddings from G2 break ties between equally scored definers (plan: G4 input embeddings.npy)
    row, emb = load_section_embeddings(out)
    candidates = match_candidates(
        def_use, doc_of, near, cfg.depends.candidates_per_section, section_cosine=lambda a, b: emb[row[a]] @ emb[row[b]]
    )
    write_jsonl(
        out / "candidates.jsonl",
        [c.record() | {"pair_id": f"{c.source}=>{c.target}"} for c in candidates],
        None,
        "pair_id",
    )
    all_cross = cross_document_ordered_pairs(list(Counter(doc_of.values()).values()))
    per_section = Counter(c.source for c in candidates)
    stats["index"] = {
        "defined_terms": len(build_index(def_use, "defines")),
        "used_terms": len(build_index(def_use, "uses")),
    }
    stats["candidates"] = {
        "pairs": len(candidates),
        "exact": sum(c.match == "exact" for c in candidates),
        "embedding": sum(c.match == "embedding" for c in candidates),
        "sections_with_candidates": len(per_section),
        "per_section_mean_over_all_sections": round(len(candidates) / n_sections, 3) if n_sections else 0,
        "cap_per_section": cfg.depends.candidates_per_section,
        "cross_document_ordered_pairs_all": all_cross,
        "reduction_ratio": round(1 - len(candidates) / all_cross, 6) if all_cross else None,
    }
    return candidates, stats


def _counterfactual_phase(
    cfg: Config, nodes: dict[str, dict], candidates: list[Candidate]
) -> tuple[list[Judgement], dict[str, Any] | None, str]:
    """Step 5: one counterfactual judgement per candidate (user -> definer only), with the first-calls stop rule.

    Returns the judgements, the stop record (or None) and the prompt version."""
    prompt = load_prompt(cfg.paths.prompts, PROMPT_NAME)
    js: list[Judgement] = []
    stopped: dict[str, Any] | None = None
    check_at = stop_check_at(len(candidates), cfg)
    t0 = time.perf_counter()
    with LLMClient(cfg) as client:
        for k, c in enumerate(candidates, 1):
            js.append(judge(client, prompt, nodes, c.source, c.target, matched_term=c.matched_term))
            progress("g4:counterfactual", k, len(candidates), t0)
            if k == check_at:
                hit = stop_rule_hit(failure_rates(js), cfg, check_at)
                if hit:
                    stopped = {"step": "counterfactual", **hit}
                    break
    return js, stopped, prompt.version


def _write_judgements(cfg: Config, js: list[Judgement], candidates: list[Candidate]) -> list[Edge]:
    """Edges, all judgements and the unsure ones to their files. Returns the edges."""
    out = cfg.out_dir
    by_pair = {(c.source, c.target): c for c in candidates}
    edges = [to_edge(j, by_pair[(j.source, j.target)], cfg.run_id) for j in js if j.outcome == "edge"]
    write_jsonl(out / "edges_depends_cross.jsonl", edges, Edge, "edge_id")
    judgements = [
        j.record() | {"pair_id": f"{j.source}=>{j.target}", "match": by_pair[(j.source, j.target)].match} for j in js
    ]
    write_jsonl(out / "depends_cross_judgements.jsonl", judgements, None, "pair_id")
    write_jsonl(
        out / "depends_cross_unsure.jsonl", [r for r in judgements if r["outcome"] == "unsure"], None, "pair_id"
    )
    return edges


def _edge_stats(
    cfg: Config, js: list[Judgement], edges: list[Edge], n_sections: int, prompt_version: str
) -> dict[str, Any]:
    return {
        "counterfactual": {
            "prompt": prompt_version,
            **call_stats(js),
            "first_calls": failure_rates(js[: cfg.depends.stop_check_calls]),
        },
        "edges": len(edges),
        "edges_per_section": round(len(edges) / n_sections, 4) if n_sections else 0.0,
        "edges_by_match": dict(Counter(e.attrs["match"] for e in edges)),
        "edge_rate_among_candidates": round(len(edges) / len(js), 4) if js else None,
    }


def run_g4(cfg: Config, candidates_only: bool = False) -> dict[str, Any]:
    nodes = load_nodes(cfg)
    sections = sections_of(nodes)
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    t_start = time.perf_counter()
    stats: dict[str, Any] = {
        **stats_header(cfg, "G4", MEASURED_RUN),
        "model": cfg.llm.model,
        "thinking": cfg.llm.thinking,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "sections": len(sections),
    }

    # 1. def-use (LLM)
    with LLMClient(cfg) as client:
        du_rows, stopped, stats["def_use"] = extract_def_use(cfg, client, nodes, sections)
    write_jsonl(cfg.out_dir / "def_use.jsonl", du_rows, None, "node_id")
    if stopped:
        stats["stopped"] = stopped
        return _finish(cfg, stats, t_start, 3)

    # 2-4. indexes, matching, candidates (e5 on terms)
    candidates, candidate_stats = _candidate_phase(cfg, {r["node_id"]: r for r in du_rows}, doc_of, len(sections))
    stats.update(candidate_stats)
    if candidates_only:
        stats["candidates_only"] = True
        return _finish(cfg, stats, t_start, None)

    # 5. counterfactual (LLM), user -> definer only
    js, stopped, prompt_version = _counterfactual_phase(cfg, nodes, candidates)
    edges = _write_judgements(cfg, js, candidates)
    stats.update(_edge_stats(cfg, js, edges, len(sections), prompt_version))
    if stopped:
        stats["stopped"] = stopped
        return _finish(cfg, stats, t_start, 3)
    stats["post_g4_checkpoint"] = {
        "rule": f"cross-document DEPENDS per section >= {CHECKPOINT_MIN_EDGES_PER_SECTION}",
        "value": stats["edges_per_section"],
        "passed": stats["edges_per_section"] >= CHECKPOINT_MIN_EDGES_PER_SECTION,
    }
    return _finish(cfg, stats, t_start, None if stats["post_g4_checkpoint"]["passed"] else 4)

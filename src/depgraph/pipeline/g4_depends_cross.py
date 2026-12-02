"""G4: DEPENDS across documents.

1. def-use extraction: the LLM reads each section once -> what it defines / uses without defining.
2. Two indexes (defined terms, used terms).
3. Matching: a section that uses term X <-> sections in OTHER documents that define X, by exact match after
   normalisation and by e5 similarity of the terms (cosine >= depends.term_match_min_cosine).
4. Keep depends.candidates_per_section best definers per section.
5. Counterfactual test only in the direction user -> definer, with the same code evidence check as G3.

Memory: the LLM is unloaded before e5 is loaded for the term embeddings, and e5 is freed before the LLM runs again.

Outputs (output/<run_id>/): def_use.jsonl, candidates.jsonl, edges_depends_cross.jsonl, depends_cross_unsure.jsonl,
depends_cross_judgements.jsonl, stats/g4_depends_cross.json, runs/<run_id>/stats_g4.json.
Exit code 3: stop rule in the first calls. Exit code 4: post-G4 checkpoint (< 0.1 cross edges per section).
"""

from __future__ import annotations

import sys
import time
from collections import Counter
from typing import Any

import numpy as np

from depgraph.config import Config
from depgraph.core.schemas import Edge, edge_id
from depgraph.core.terms import (
    Candidate,
    build_index,
    clean_terms,
    match_candidates,
    nearest_defined,
    normalise_term,
    unique_terms,
)
from depgraph.infra.jsonl import read_jsonl, write_json, write_jsonl
from depgraph.infra.llm import LLMClient, load_prompt
from depgraph.infra.runinfo import now_utc, record_stage
from depgraph.pipeline.depends import PROMPT_NAME, Judgement, call_stats, failure_rates, judge, page_title

DEF_USE_PROMPT = "def_use_extract_v1"


class StopRule(SystemExit):
    pass


def _progress(tag: str, k: int, n: int, t0: float) -> None:
    if k % 25 == 0 or k == n:
        print(f"[g4:{tag}] {k}/{n} calls, {time.perf_counter() - t0:.0f}s", file=sys.stderr, flush=True)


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
    stopped = None
    for k, s in enumerate(sections, 1):
        res = client.call(
            prompt, title=page_title(nodes, s["doc_id"]), heading=" > ".join(s["heading_path"]), text=s["text"]
        )
        p = res.parsed
        ok = isinstance(p, dict) and isinstance(p.get("defines"), list) and isinstance(p.get("uses"), list)
        parse_fail += not ok
        hits += res.cache_hit
        tokens_in += res.prompt_tokens or 0
        tokens_out += res.completion_tokens or 0
        if res.seconds is not None:
            secs.append(res.seconds)
        defines = clean_terms(p.get("defines") if ok else None, limit)
        def_norm = {normalise_term(t) for t in defines}
        uses = [t for t in clean_terms(p.get("uses") if ok else None, limit) if normalise_term(t) not in def_norm]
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
        _progress("def_use", k, len(sections), t0)
        n_check = cfg.depends.stop_check_calls
        if k == n_check and parse_fail / n_check > cfg.depends.stop_max_rate:
            stopped = {
                "step": "def_use",
                "after_calls": n_check,
                "parse_error": parse_fail,
                "parse_error_rate": round(parse_fail / n_check, 4),
                "limit": cfg.depends.stop_max_rate,
            }
            break
    secs.sort()
    stats = {
        "calls": len(rows),
        "cache_hits": hits,
        "new_calls": len(rows) - hits,
        "parse_error": parse_fail,
        "parse_error_rate": round(parse_fail / len(rows), 4) if rows else 0.0,
        "prompt_tokens": tokens_in,
        "completion_tokens": tokens_out,
        "llm_seconds_total": round(sum(secs), 1),
        "seconds_per_call_mean": round(sum(secs) / len(secs), 2) if secs else None,
        "seconds_per_call_median": secs[len(secs) // 2] if secs else None,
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
    from depgraph.pipeline.g2_related import embed_texts  # loads e5 on the configured device and frees it afterwards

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


def run_g4(cfg: Config, candidates_only: bool = False) -> dict[str, Any]:
    out = cfg.out_dir
    if not (out / "nodes.jsonl").exists():
        raise SystemExit("STOP: nodes.jsonl not found; run g1 first")
    nodes = {n["node_id"]: n for n in read_jsonl(out / "nodes.jsonl")}
    sections = sorted((n for n in nodes.values() if n["node_type"] == "Section"), key=lambda n: n["node_id"])
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    t_start = time.perf_counter()
    stats: dict[str, Any] = {
        "stage": "G4",
        "run_id": cfg.run_id,
        "created_at": now_utc(),
        "measured": "all values are counted from this run; nothing is estimated",
        "model": cfg.llm.model,
        "thinking": cfg.llm.thinking,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "sections": len(sections),
    }

    def finish(code: int | None) -> dict[str, Any]:
        stats["wall_seconds"] = round(time.perf_counter() - t_start, 1)
        write_json(out / "stats" / "g4_depends_cross.json", stats)
        write_json(cfg.run_dir / "stats_g4.json", stats)
        record_stage(cfg, "g4", {"edges": stats.get("edges"), "stopped": stats.get("stopped")})
        if code is not None:
            raise StopRule(code)
        return stats

    # 1. def-use (LLM)
    client = LLMClient(cfg)
    try:
        du_rows, stopped, stats["def_use"] = extract_def_use(cfg, client, nodes, sections)
        client.unload()
    finally:
        client.close()
    write_jsonl(out / "def_use.jsonl", du_rows, None, "node_id")
    if stopped:
        stats["stopped"] = stopped
        return finish(3)
    def_use = {r["node_id"]: r for r in du_rows}

    # 2-4. indexes, matching, candidates (e5 on terms)
    used, defined = unique_terms(def_use, "uses"), unique_terms(def_use, "defines")
    near, stats["term_matching"] = term_similarity(cfg, used, defined)
    # section embeddings from G2 break ties between equally scored definers (plan: G4 input embeddings.npy)
    emb_path, ids_path = out / "embeddings.npy", out / "embeddings_ids.json"
    if not (emb_path.exists() and ids_path.exists()):
        raise SystemExit("STOP: embeddings.npy not found; run g2 first")
    import json as _json

    row = {nid: i for i, nid in enumerate(_json.loads(ids_path.read_text(encoding="utf-8"))["node_ids"])}
    emb = np.load(emb_path).astype(np.float64)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    candidates = match_candidates(
        def_use, doc_of, near, cfg.depends.candidates_per_section, section_cosine=lambda a, b: emb[row[a]] @ emb[row[b]]
    )
    write_jsonl(
        out / "candidates.jsonl",
        [c.record() | {"pair_id": f"{c.source}=>{c.target}"} for c in candidates],
        None,
        "pair_id",
    )
    sizes = Counter(doc_of.values())
    all_cross = len(sections) ** 2 - sum(n * n for n in sizes.values())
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
        "per_section_mean_over_all_sections": round(len(candidates) / len(sections), 3) if sections else 0,
        "cap_per_section": cfg.depends.candidates_per_section,
        "cross_document_ordered_pairs_all": all_cross,
        "reduction_ratio": round(1 - len(candidates) / all_cross, 6) if all_cross else None,
    }

    if candidates_only:
        stats["candidates_only"] = True
        return finish(None)

    # 5. counterfactual (LLM), user -> definer only
    prompt = load_prompt(cfg.paths.prompts, PROMPT_NAME)
    client = LLMClient(cfg)
    js: list[Judgement] = []
    by_pair = {(c.source, c.target): c for c in candidates}
    t0 = time.perf_counter()
    stopped = None
    try:
        for k, c in enumerate(candidates, 1):
            js.append(judge(client, prompt, nodes, c.source, c.target, matched_term=c.matched_term))
            _progress("counterfactual", k, len(candidates), t0)
            n_check = cfg.depends.stop_check_calls
            if k == n_check:
                r = failure_rates(js)
                if (
                    r["parse_error_rate"] > cfg.depends.stop_max_rate
                    or r["evidence_missing_rate"] > cfg.depends.stop_max_rate
                ):
                    stopped = {
                        "step": "counterfactual",
                        "after_calls": n_check,
                        "limit": cfg.depends.stop_max_rate,
                        **r,
                    }
                    break
    finally:
        client.close()

    edges = [to_edge(j, by_pair[(j.source, j.target)], cfg.run_id) for j in js if j.outcome == "edge"]
    write_jsonl(out / "edges_depends_cross.jsonl", edges, Edge, "edge_id")
    judgements = [
        j.record() | {"pair_id": f"{j.source}=>{j.target}", "match": by_pair[(j.source, j.target)].match} for j in js
    ]
    write_jsonl(out / "depends_cross_judgements.jsonl", judgements, None, "pair_id")
    write_jsonl(
        out / "depends_cross_unsure.jsonl", [r for r in judgements if r["outcome"] == "unsure"], None, "pair_id"
    )

    n_sec = len(sections)
    stats["counterfactual"] = {
        "prompt": prompt.version,
        **call_stats(js),
        "first_calls": failure_rates(js[: cfg.depends.stop_check_calls]),
    }
    stats["edges"] = len(edges)
    stats["edges_per_section"] = round(len(edges) / n_sec, 4) if n_sec else 0.0
    stats["edges_by_match"] = dict(Counter(e.attrs["match"] for e in edges))
    stats["edge_rate_among_candidates"] = round(len(edges) / len(js), 4) if js else None
    if stopped:
        stats["stopped"] = stopped
        return finish(3)
    stats["post_g4_checkpoint"] = {
        "rule": "cross-document DEPENDS per section >= 0.1",
        "value": stats["edges_per_section"],
        "passed": stats["edges_per_section"] >= 0.1,
    }
    return finish(None if stats["post_g4_checkpoint"]["passed"] else 4)

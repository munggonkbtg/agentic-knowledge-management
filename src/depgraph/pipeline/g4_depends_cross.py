"""G4: DEPENDS across documents.

1. def-use extraction: the LLM reads each section once -> what it defines / uses without defining.
2. Two indexes (defined terms, used terms).
3. Matching: a section that uses term X <-> sections in OTHER documents that define X, by exact match after
   normalisation and by embedding similarity of the terms (cosine >= depends.term_match_min_cosine).
4. Keep depends.candidates_per_section best definers per section, ranked by term score x IDF; terms under
   depends.min_term_idf are not matched; sections under depends.min_tokens, and sections whose heading is in
   depends.skip_headings, get no def-use call, so they are neither source nor target.
5. Counterfactual test only in the direction user -> definer, with the same code evidence check as G3; with
   `depends.mode: grouped` (experimental) one call per user section with its candidate definers, unclear answers
   re-asked pair by pair, as in G3.

Memory: the embedding model is freed before the LLM runs again. The LLM server is not asked to unload:
if it shares the GPU with the embedding model, stop it during the term embeddings or set EMBEDDING_DEVICE=cpu.

Outputs (output/<run_id>/): def_use.jsonl, candidates.jsonl, edges_depends_cross.jsonl, depends_cross_unsure.jsonl,
depends_cross_judgements.jsonl, stats/g4_depends_cross.json, runs/<run_id>/stats_g4.json.
Exit code 3: stop rule in the first calls. Exit code 4: post-G4 checkpoint (< 0.1 cross edges per section).
"""

from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

from depgraph.clients.embedding import embed_texts, load_section_embeddings
from depgraph.clients.llm import CallResult, LLMClient, in_order, load_prompt
from depgraph.core.config import CHECKPOINT_MIN_EDGES_PER_SECTION, Config
from depgraph.core.errors import StopRuleError
from depgraph.core.files import sha256_by_name, write_jsonl
from depgraph.core.runrecord import record_stage
from depgraph.graph.schemas import Edge, edge_id
from depgraph.graph.stats import cross_document_ordered_pairs
from depgraph.pipeline.common import (
    MEASURED_RUN,
    keep_inputs_record,
    load_nodes,
    progress,
    sections_of,
    stats_header,
    write_stage_stats,
)
from depgraph.pipeline.depends import (
    DEF_USE_PROMPT,
    STOP_MESSAGE,
    Judgement,
    answered_by_group,
    call_stats,
    failure_rates,
    group_pairs,
    heading_skipped,
    judge,
    page_title,
    run_grouped,
    stop_check_at,
    stop_rule_hit,
    usage_stats,
    whole_run_hit,
)

# ---------------------------------------------------------------- step 1: def-use

DEFAULT_DOMAIN = "the subject of these documents"  # used when dataset.yaml sets no `domain`


def dataset_domain(cfg: Config) -> str:
    """`domain` from dataset.yaml, as G0 recorded it in the corpus manifest; DEFAULT_DOMAIN when unset (or before
    G0 has written a corpus, as in unit tests)."""
    path = cfg.corpus_dir / "manifest.json"
    spec = json.loads(path.read_text(encoding="utf-8"))["dataset"]["spec"] if path.exists() else {}
    return spec.get("domain") or DEFAULT_DOMAIN


def extract_def_use(
    cfg: Config, client: LLMClient, nodes: dict[str, dict], sections: list[dict]
) -> tuple[list[dict], dict[str, Any] | None, dict[str, Any]]:
    prompt = load_prompt(cfg.paths.prompts, DEF_USE_PROMPT)
    limit = cfg.depends.max_terms
    rows: list[dict] = []
    t0 = time.perf_counter()
    results: list[CallResult] = []
    parse_fail = 0
    stopped: dict[str, Any] | None = None
    n_check = stop_check_at(len(sections), cfg)
    domain = dataset_domain(cfg)

    def ask(s: dict) -> CallResult:
        return client.call(
            prompt,
            domain=domain,
            title=page_title(nodes, s["doc_id"]),
            heading=" > ".join(s["heading_path"]),
            text=s["text"],
        )

    answers = in_order(ask, sections, n_check, cfg.llm.concurrency)
    for k, (s, res) in enumerate(zip(sections, answers, strict=False), 1):
        p = res.parsed
        d = p if isinstance(p, dict) else {}
        ok = isinstance(d.get("defines"), list) and isinstance(d.get("uses"), list)
        parse_fail += not ok
        results.append(res)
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
        if k == n_check:
            rates = {"parse_error": parse_fail, "parse_error_rate": round(parse_fail / n_check, 4)}
            if stop_rule_hit(rates, cfg, n_check):
                # key order kept stable: the stdout summary is not sorted
                stopped = {"step": "def_use", "after_calls": n_check, **rates, "limit": cfg.depends.stop_max_rate}
                break
    if not stopped and rows:
        rates = {"parse_error": parse_fail, "parse_error_rate": round(parse_fail / len(rows), 4)}
        hit = whole_run_hit(rates, cfg, len(rows), n_check)
        stopped = {"step": "def_use", **hit} if hit else None
    stats = {
        **usage_stats(results),
        "parse_error": parse_fail,
        "parse_error_rate": round(parse_fail / len(rows), 4) if rows else 0.0,
        "sections_with_defines": sum(bool(r["defines"]) for r in rows),
        "sections_with_uses": sum(bool(r["uses"]) for r in rows),
        "defines_per_section_mean": round(sum(len(r["defines"]) for r in rows) / len(rows), 2) if rows else 0,
        "uses_per_section_mean": round(sum(len(r["uses"]) for r in rows) / len(rows), 2) if rows else 0,
        "prompt": prompt.version,
    }
    return rows, stopped, stats


# ---------------------------------------------------------------- step 3: term similarity with the embedding model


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
    # quantiles over pairs of different terms: blank out each term paired with itself, in place (no n*m copy)
    col = {t: j for j, t in enumerate(defined)}
    same = [(i, col[t]) for i, t in enumerate(used) if t in col]
    for i, j in same:
        sims[i, j] = np.nan
    q = np.nanquantile(sims, [0, 0.5, 0.9, 0.99, 1]).round(4).tolist() if sims.size > len(same) else []
    return near, {
        "used_terms": len(used),
        "defined_terms": len(defined),
        "encode_seconds": info["encode_seconds"],
        "load_seconds": info.get("load_seconds", 0.0),  # the embedding model is loaded only for uncached terms
        "terms_cached": info.get("cached", 0),
        "terms_embedded": info.get("embedded", len(used) + len(defined)),
        "min_cosine": cfg.depends.term_match_min_cosine,
        "term_cosine_quantiles_min_p50_p90_p99_max": q,
        "used_terms_with_embedding_match": len(near),
    }


# ---------------------------------------------------------------- stage


def to_edge(j: Judgement, c: Candidate, run_id: str, prompt: str, grouped_prompt: str | None = None) -> Edge:
    """`method` and `prompt` name the judge that gave the edge: per pair (`def_use+counterfactual`) or a grouped
    answer (`def_use+grouped-counterfactual`, the grouped prompt)."""
    grouped = answered_by_group(j)
    return Edge(
        edge_id=edge_id("DEPENDS", j.source, j.target),
        edge_type="DEPENDS",
        source=j.source,
        target=j.target,
        cross_document=True,
        directed=True,
        method="def_use+grouped-counterfactual" if grouped else "def_use+counterfactual",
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
            "prompt": grouped_prompt if grouped and grouped_prompt else prompt,
        },
    )


def _finish(cfg: Config, stats: dict[str, Any], t_start: float, code: int | None) -> dict[str, Any]:
    """Write the stats and run record; raise StopRuleError for code 3 (first-calls rule) or 4 (post-G4 checkpoint)."""
    stats["wall_seconds"] = round(time.perf_counter() - t_start, 1)
    if code == 3:
        keep_inputs_record(cfg, "g4_depends_cross", stats)
    write_stage_stats(cfg, "g4_depends_cross", "stats_g4", stats)
    record_stage(cfg, "g4", {"edges": stats.get("edges"), "stopped": stats.get("stopped")})
    cfg.layout.running("g4").unlink(missing_ok=True)
    if code is not None:
        reason = (
            f"post-G4 checkpoint: fewer than {CHECKPOINT_MIN_EDGES_PER_SECTION} cross-document DEPENDS per section"
            if code == 4
            else f"{STOP_MESSAGE}; `depgraph cache-clean` lists the cached bad answers"
        )
        raise StopRuleError(f"STOP: {reason}; see {cfg.layout.stats('g4_depends_cross')}", code)
    return stats


def _candidate_phase(
    cfg: Config, def_use: dict[str, dict], doc_of: dict[str, str], n_sections: int
) -> tuple[list[Candidate], dict[str, Any]]:
    """Steps 2-4: term indexes, matching (embeddings of terms), capped candidates. Writes candidates.jsonl.

    Returns the candidates and the stats keys term_matching, index, candidates (in that order)."""
    stats: dict[str, Any] = {}
    used, defined = unique_terms(def_use, "uses"), unique_terms(def_use, "defines")
    near, stats["term_matching"] = term_similarity(cfg, used, defined)
    # section embeddings from G2 break ties between equally scored definers (plan: G4 input embeddings.npy)
    row, emb = load_section_embeddings(cfg.layout, doc_of, cfg.embedding)
    candidates = match_candidates(
        def_use,
        doc_of,
        near,
        cfg.depends.candidates_per_section,
        section_cosine=lambda a, b: emb[row[a]] @ emb[row[b]],
        min_idf=cfg.depends.min_term_idf,
    )
    idf = term_idf(def_use, doc_of)
    write_jsonl(
        cfg.layout.candidates,
        [c.record() | {"pair_id": f"{c.source}=>{c.target}"} for c in candidates],
        None,
        "pair_id",
    )
    all_cross = cross_document_ordered_pairs(list(Counter(doc_of.values()).values()))
    per_section = Counter(c.source for c in candidates)
    stats["index"] = {
        "defined_terms": len(build_index(def_use, "defines")),
        "used_terms": len(build_index(def_use, "uses")),
        "min_term_idf": cfg.depends.min_term_idf,
        # the commonest terms left out of matching, with their IDF
        "terms_below_min_idf": sorted(
            ([t, round(v, 3)] for t, v in idf.items() if v < cfg.depends.min_term_idf), key=lambda x: (x[1], x[0])
        )[:50],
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
) -> tuple[list[Judgement], dict[str, Any] | None, str, dict[str, Any]]:
    """Step 5: one counterfactual judgement per candidate (user -> definer only), with the first-calls stop rule.
    `depends.mode: grouped` (experimental) groups the candidates by source section and asks `judge_group` with each
    candidate's matched term, then re-asks unclear answers pair by pair (`depends.run_grouped`).

    Returns the judgements, the stop record (or None), the prompt version and the mode's stats."""
    prompt = load_prompt(cfg.paths.prompts, cfg.depends.prompt)
    if cfg.depends.mode == "grouped":
        groups = group_pairs([(c.source, c.target) for c in candidates], nodes, cfg.depends.max_group_tokens)
        terms = {(c.source, c.target): c.matched_term for c in candidates}
        with LLMClient(cfg) as client:
            gjs, gstopped, mode_stats = run_grouped(cfg, client, nodes, groups, prompt, terms=terms, tag="g4")
        return gjs, gstopped, prompt.version, mode_stats
    js: list[Judgement] = []
    stopped: dict[str, Any] | None = None
    check_at = stop_check_at(len(candidates), cfg)
    t0 = time.perf_counter()
    with LLMClient(cfg) as client:
        answers = in_order(
            lambda c: judge(client, prompt, nodes, c.source, c.target, matched_term=c.matched_term),
            candidates,
            check_at,
            cfg.llm.concurrency,
        )
        for k, j in enumerate(answers, 1):
            js.append(j)
            progress("g4:counterfactual", k, len(candidates), t0)
            if k == check_at:
                hit = stop_rule_hit(failure_rates(js), cfg, check_at)
                if hit:
                    stopped = {"step": "counterfactual", **hit}
                    break
        hit = None if stopped else whole_run_hit(failure_rates(js), cfg, len(js), check_at)
        stopped = stopped or ({"step": "counterfactual", **hit} if hit else None)
    return js, stopped, prompt.version, {"mode": "pair"}


def _write_judgements(cfg: Config, js: list[Judgement], candidates: list[Candidate], write: bool = True) -> list[Edge]:
    """Edges, all judgements and the unsure ones to their files (unless `write` is off: a stopped step keeps the
    previous files). Returns the edges."""
    lay = cfg.layout
    by_pair = {(c.source, c.target): c for c in candidates}
    edges = [
        to_edge(j, by_pair[(j.source, j.target)], cfg.run_id, cfg.depends.prompt, cfg.depends.grouped_prompt)
        for j in js
        if j.outcome == "edge"
    ]
    if not write:
        return edges
    write_jsonl(lay.edges_depends_cross, edges, Edge, "edge_id")
    judgements = [
        j.record() | {"pair_id": f"{j.source}=>{j.target}", "match": by_pair[(j.source, j.target)].match} for j in js
    ]
    write_jsonl(lay.depends_cross_judgements, judgements, None, "pair_id")
    write_jsonl(lay.depends_cross_unsure, [r for r in judgements if r["outcome"] == "unsure"], None, "pair_id")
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
    lay = cfg.layout
    read = sha256_by_name(lay.root, [lay.nodes, lay.embeddings, lay.embedding_ids])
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

    # the edge and judgement files are replaced only when the step ends without a stop; until then the marker says
    # that G4 has not finished, and G5 refuses the run (QA-016)
    cfg.layout.running("g4").parent.mkdir(parents=True, exist_ok=True)
    cfg.layout.running("g4").write_text("", encoding="utf-8")

    # 1. def-use (LLM), on sections long enough to define or use anything
    long_enough = [s for s in sections if s.get("n_tokens", 0) >= cfg.depends.min_tokens]
    stats["sections_skipped_short"] = len(sections) - len(long_enough)
    if cfg.depends.skip_headings:  # neither source nor target: such a section gets no def-use call
        kept = [s for s in long_enough if not heading_skipped(s, cfg.depends.skip_headings)]
        stats["sections_skipped_heading"] = len(long_enough) - len(kept)
        long_enough = kept
    with LLMClient(cfg) as client:
        du_rows, stopped, stats["def_use"] = extract_def_use(cfg, client, nodes, long_enough)
    write_jsonl(cfg.layout.def_use, du_rows, None, "node_id")
    if stopped:
        stats["stopped"] = stopped
        stats["parse_error_call_ids"] = sorted({r["llm_call_id"] for r in du_rows if not r["parse_ok"]})  # cache-clean
        return _finish(cfg, stats, t_start, 3)

    # 2-4. indexes, matching, candidates (embeddings of terms)
    candidates, candidate_stats = _candidate_phase(cfg, {r["node_id"]: r for r in du_rows}, doc_of, len(sections))
    stats.update(candidate_stats)
    if candidates_only:  # no judgements: an earlier run's edges must not be left for G5 to load
        for f in (cfg.layout.edges_depends_cross, cfg.layout.depends_cross_judgements, cfg.layout.depends_cross_unsure):
            f.unlink(missing_ok=True)
        stats["candidates_only"] = True
        return _finish(cfg, stats, t_start, None)

    # 5. counterfactual (LLM), user -> definer only
    js, stopped, prompt_version, mode_stats = _counterfactual_phase(cfg, nodes, candidates)
    edges = _write_judgements(cfg, js, candidates, write=not stopped)
    stats.update(_edge_stats(cfg, js, edges, len(sections), prompt_version))
    if mode_stats["mode"] == "grouped":  # counterfactual calls / tokens count LLM calls (grouped + re-asked)
        stats["counterfactual"].update(mode_stats.pop("usage_all_calls"))
        stats["edges_by_method"] = dict(Counter(e.method for e in edges))
    stats["counterfactual"]["mode"] = mode_stats.pop("mode")
    stats["counterfactual"].update(mode_stats)
    if stopped:
        stats["stopped"] = stopped
        stats["parse_error_call_ids"] = sorted({j.llm_call_id for j in js if j.outcome == "parse_error"})  # cache-clean
        return _finish(cfg, stats, t_start, 3)
    outputs = [lay.def_use, lay.candidates, lay.edges_depends_cross, lay.depends_cross_judgements]
    stats["inputs_sha256"] = read
    stats["outputs_sha256"] = sha256_by_name(lay.root, [*outputs, lay.depends_cross_unsure])
    stats["post_g4_checkpoint"] = {
        "rule": f"cross-document DEPENDS per section >= {CHECKPOINT_MIN_EDGES_PER_SECTION}",
        "value": stats["edges_per_section"],
        "passed": stats["edges_per_section"] >= CHECKPOINT_MIN_EDGES_PER_SECTION,
    }
    return _finish(cfg, stats, t_start, None if stats["post_g4_checkpoint"]["passed"] else 4)


# ---------------------------------------------------------------- terms and candidates
# Definition-usage term handling for G4: normalisation, indexes and candidate matching (pure functions).

_STRIP = re.compile(r"[`\"'*_()\[\]{}<>]")
_WS = re.compile(r"\s+")


def _keep(c: str) -> bool:
    """A term character: letters, digits, `_./-`, spaces, and combining marks (Thai vowels and tone marks are
    category Mn/Mc, not \\w: dropping them made "ที่" equal "ท")."""
    return c.isalnum() or c in "_./-" or c.isspace() or unicodedata.category(c).startswith("M")


def singular(word: str) -> str:
    """Very light English singular for the last word only; applied the same way on both sides."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def normalise_term(term: str) -> str:
    """lowercase, NFKC, markup and punctuation removed, whitespace collapsed, last word singular."""
    t = unicodedata.normalize("NFKC", term).lower()
    t = _STRIP.sub(" ", t)
    t = "".join(c if _keep(c) else " " for c in t)
    t = _WS.sub(" ", t).strip(" .-/")
    if not t:
        return ""
    words = t.split(" ")
    words[-1] = singular(words[-1])
    return " ".join(words)


def clean_terms(raw: object, limit: int) -> list[str]:
    """Keep up to `limit` distinct non-empty string terms, in the model's order."""
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for t in raw:
        if not isinstance(t, str):
            continue
        t = _WS.sub(" ", t).strip()
        n = normalise_term(t)
        if n and n not in seen:
            seen.add(n)
            out.append(t)
        if len(out) >= limit:
            break
    return out


@dataclass(frozen=True)
class Candidate:
    source: str  # the section that uses the term (dependent)
    target: str  # the section in another document that defines it (dependency)
    matched_term: str  # the term as the user section wrote it
    defined_term: str  # the term as the defining section wrote it
    match: str  # exact | embedding
    score: float
    section_cosine: float = 0.0  # embedding cosine of the two sections; breaks ties between equal term scores
    term_idf: float = 1.0  # how specific the defined term is: ln((n_docs + 1) / docs naming it), see term_idf()

    def record(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "matched_term": self.matched_term,
            "defined_term": self.defined_term,
            "match": self.match,
            "score": self.score,
            "section_cosine": self.section_cosine,
            "term_idf": self.term_idf,
        }


def build_index(def_use: dict[str, dict], key: str) -> dict[str, list[tuple[str, str]]]:
    """normalised term -> [(node_id, original term)] for key 'defines' or 'uses'."""
    idx: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for node_id in sorted(def_use):
        for t in def_use[node_id].get(key, []):
            n = normalise_term(t)
            if n:
                idx[n].append((node_id, t))
    return dict(idx)


def match_candidates(
    def_use: dict[str, dict],
    doc_of: dict[str, str],
    similar: dict[str, list[tuple[str, float]]],
    per_section: int,
    section_cosine: Callable[[str, str], float] | None = None,
    min_idf: float = 0.0,
) -> list[Candidate]:
    """Pair each section with sections in OTHER documents that define a term it uses.

    `similar` maps a normalised used term to [(normalised defined term, cosine)] found by embedding
    (exact matches need not be listed). Per (user, definer) the best-scoring term is kept; then each user
    section keeps its `per_section` best definers: term score x term IDF desc (a specific term beats one that every
    page names, such as "pod", a term with IDF under `min_idf` is never matched), exact
    before embedding, then the embedding cosine
    of the two sections desc (`section_cosine(user, definer)`), then node_id. Without the section cosine, ties
    among exact matches (all 1.0) would be decided by node_id, i.e. by alphabetical page path.
    """
    sim = section_cosine or (lambda a, b: 0.0)
    defs = build_index(def_use, "defines")
    idf = term_idf(def_use, doc_of)
    best: dict[tuple[str, str], Candidate] = {}
    for user in sorted(def_use):
        own = {normalise_term(t) for t in def_use[user].get("defines", [])}
        for used in def_use[user].get("uses", []):
            u = normalise_term(used)
            if not u or u in own:
                continue
            options: list[tuple[str, str, float]] = [(u, "exact", 1.0)] if u in defs else []
            options += [(d, "embedding", s) for d, s in similar.get(u, []) if d != u and d in defs]
            for d_norm, how, score in options:
                if idf[d_norm] < min_idf:
                    continue
                for definer, d_orig in defs[d_norm]:
                    if doc_of[definer] == doc_of[user]:
                        continue
                    c = Candidate(
                        user,
                        definer,
                        used,
                        d_orig,
                        how,
                        round(score, 6),
                        round(float(sim(user, definer)), 6),
                        round(idf[d_norm], 6),
                    )
                    k = (user, definer)
                    if k not in best or _rank(c) < _rank(best[k]):
                        best[k] = c
    by_user: dict[str, list[Candidate]] = defaultdict(list)
    for c in best.values():
        by_user[c.source].append(c)
    out: list[Candidate] = []
    for user in sorted(by_user):
        out += sorted(by_user[user], key=_rank)[:per_section]
    return out


def _rank(c: Candidate) -> tuple:
    return (-c.score * c.term_idf, c.match != "exact", -c.section_cosine, c.target, c.matched_term)


def term_idf(def_use: dict[str, dict], doc_of: dict[str, str]) -> dict[str, float]:
    """normalised term -> ln((n_docs + 1) / documents whose sections define or use it).

    Smoothed so a term in every document still ranks (last) instead of vanishing: in a two-document corpus every
    shared term is in every document, and it is exactly the cross-document link G4 looks for."""
    docs: dict[str, set[str]] = defaultdict(set)
    for node_id, du in def_use.items():
        for t in (*du.get("defines", []), *du.get("uses", [])):
            if n := normalise_term(t):
                docs[n].add(doc_of[node_id])
    n_docs = len(set(doc_of.values()))
    return {t: math.log((n_docs + 1) / len(d)) for t, d in docs.items()}


def unique_terms(def_use: dict[str, dict], key: str) -> list[str]:
    return sorted({normalise_term(t) for d in def_use.values() for t in d.get(key, []) if normalise_term(t)})


def nearest_defined(
    used: Iterable[str],
    defined: list[str],
    sims: np.ndarray,
    min_cosine: float,
    used_index: dict[str, int],
    def_index: dict[str, int],
) -> dict[str, list[tuple[str, float]]]:
    """For each used term, defined terms with cosine >= min_cosine (sims = used x defined matrix)."""
    used = list(used)
    row_term = {used_index[u]: u for u in used}
    col_term = {def_index[d]: d for d in defined}
    hits: dict[str, list[tuple[str, float]]] = {}
    for r, c in np.argwhere(sims >= min_cosine).tolist():  # numpy finds the cells; Python sees only the hits
        if r in row_term and c in col_term:
            hits.setdefault(row_term[r], []).append((col_term[c], float(sims[r, c])))
    return {u: sorted(hits[u], key=lambda x: (-x[1], x[0])) for u in used if u in hits}

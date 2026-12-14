"""Mode B of the phase-8 experiment: local update (docs/upload_experiment_plan.md section 3, decision 83).

Starts from the files of a base run and the G1 nodes after an upload, and recomputes only what touches the
sections that changed. Everything else keeps the base run's result:

- RELATED: pairs between two unchanged sections keep their base cosine and ranks. A changed section gets its own
  top-k over the whole corpus and every pair at or above the lowest cosine threshold. Unchanged sections keep their
  neighbour lists, so their rank of a changed section is None (left at "beyond top-k").
- DEPENDS within a document: every window pair of a changed document is judged again; other documents keep their
  edges.
- DEPENDS across documents: a changed section gets def-use, term matching and its best candidates against
  definers in the whole corpus, as G4 does. An unchanged section keeps its candidate list (no new definers); a
  candidate whose definer was removed is dropped, one whose definer changed is judged again.

A section counts as changed when it is new, or its text, heading path or page title differs from the base run;
a document counts as changed when it has a changed or removed section. Asking the cache more than needed costs
nothing: the cost of B is the LLM requests and the texts to embed that are not in the base run's caches.

The LLM answers and the vectors are read from the caches in `cfg.paths.cache`, which the experiment runner points
at mode A's caches after the same upload, so B and A differ only in what they recompute (plan 5.2 step 4). The
runner also points the LLM at an unreachable port, so a request missing from that cache fails instead of going out.

Reuses the stages' own functions (G2 neighbour order and edge, G3 window and judgement, G4 def-use, term matching,
candidates and judgement); no stage is changed. Not part of an installed package (decision 83).
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.core.config import Config
from depgraph.core.layout import RunLayout
from depgraph.g2_related import COSINE_DECIMALS, _related_edge
from depgraph.g3_depends_within import to_edge as within_edge
from depgraph.g4_depends_cross import (
    Candidate,
    extract_def_use,
    match_candidates,
    term_similarity,
    unique_terms,
)
from depgraph.g4_depends_cross import to_edge as cross_edge
from depgraph.shared.common import load_nodes, sections_of
from depgraph.shared.depends import Judgement, judge, page_title, window_pairs
from depgraph.shared.embedding import CACHE_FILE, VECTOR_KEYS, cache_key, check_same_model, embed_texts, normalise_rows
from depgraph.shared.files import read_jsonl, write_json, write_jsonl
from depgraph.shared.llm import LLMClient, load_prompt
from depgraph.shared.schemas import Edge

LOCAL_VERSION = "local-update-v1"
LLM_CACHE_FILE = "llm.sqlite"


# ---------------------------------------------------------------- what changed


@dataclass(frozen=True)
class Change:
    changed: frozenset[str]  # Section node_ids that are new or differ from the base run
    removed: frozenset[str]  # Section node_ids of the base run that are gone
    changed_docs: frozenset[str]  # documents holding a changed or removed section

    @property
    def touched(self) -> frozenset[str]:
        return self.changed | self.removed


def _signature(nodes: dict[str, dict], s: dict) -> tuple:
    """What G2-G4 read of a section: its text, heading path and page title."""
    return (s["doc_id"], s.get("content_hash") or s["text"], tuple(s["heading_path"]), page_title(nodes, s["doc_id"]))


def diff_sections(base_nodes: dict[str, dict], nodes: dict[str, dict]) -> Change:
    base = {s["node_id"]: _signature(base_nodes, s) for s in sections_of(base_nodes)}
    now = {s["node_id"]: _signature(nodes, s) for s in sections_of(nodes)}
    changed = frozenset(n for n, sig in now.items() if base.get(n) != sig)
    removed = frozenset(set(base) - set(now))
    docs = {now[n][0] for n in changed} | {base[n][0] for n in removed}
    return Change(changed, removed, frozenset(docs))


# ---------------------------------------------------------------- cost: what the base caches did not hold


def _present(path: Path, table: str, keys: list[str]) -> set[str]:
    if not keys or not path.exists():
        return set()
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        found: set[str] = set()
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            found |= {r[0] for r in db.execute(f"SELECT key FROM {table} WHERE key IN ({marks})", chunk)}
        return found
    finally:
        db.close()


@dataclass
class Cost:
    """Distinct LLM request keys and texts to embed per step, and how many of them the base caches lacked."""

    base_cache: Path
    known: frozenset[str] = frozenset()  # keys paid for after the base run (earlier events of a cumulative sequence)
    llm: dict[str, list[str]] = field(default_factory=dict)
    texts: dict[str, list[str]] = field(default_factory=dict)

    def add_llm(self, step: str, keys: list[str]) -> None:
        self.llm.setdefault(step, []).extend(keys)

    def add_texts(self, step: str, texts: list[str]) -> None:
        self.texts.setdefault(step, []).extend(texts)

    def summary(self, cfg: Config) -> dict[str, Any]:
        new_keys: set[str] = set()

        def count(distinct: list[str], db: Path, table: str) -> int:
            fresh = set(distinct) - _present(db, table, distinct) - self.known
            new_keys.update(fresh)
            return len(fresh)

        llm: dict[str, Any] = {}
        for step, keys in self.llm.items():
            distinct = list(dict.fromkeys(keys))
            n = count(distinct, self.base_cache / LLM_CACHE_FILE, "calls")
            llm[step] = {"requests": len(distinct), "not_in_base_cache": n}
        emb: dict[str, Any] = {}
        for step, texts in self.texts.items():
            distinct = list(dict.fromkeys(cache_key(cfg.embedding, t) for t in texts))
            n = count(distinct, self.base_cache / CACHE_FILE, "vectors")
            emb[step] = {"texts": len(distinct), "not_in_base_cache": n}
        total = sum(v["not_in_base_cache"] for v in llm.values())
        return {"llm": llm, "llm_not_in_base_cache": total, "embedding": emb, "new_keys": sorted(new_keys)}


def _rebase(rows: list[dict], run_id: str) -> list[Edge]:
    """Base-run edges kept by B, written under B's run_id."""
    return [Edge(**(e | {"run_id": run_id})) for e in rows]


# ---------------------------------------------------------------- RELATED (G2)


def _section_vectors(
    cfg: Config, base: RunLayout, sections: list[dict], change: Change, cost: Cost
) -> tuple[list[str], np.ndarray]:
    """Unit-length float64 vectors in node_id order: base rows for unchanged sections, the cache for changed ones."""
    ids_doc = json.loads(base.embedding_ids.read_text(encoding="utf-8"))
    check_same_model(ids_doc, cfg.embedding)  # base rows and freshly encoded rows are stacked below
    base_ids = ids_doc["node_ids"]
    base_row = {n: i for i, n in enumerate(base_ids)}
    base_vecs = np.load(base.embeddings)
    todo = [s for s in sections if s["node_id"] in change.changed]
    texts = [s["text"] for s in todo]
    cost.add_texts("g2_sections", texts)
    new_vecs, _ = embed_texts(cfg, texts) if todo else (np.zeros((0, base_vecs.shape[1]), np.float32), {})
    new_row = {s["node_id"]: i for i, s in enumerate(todo)}
    ids = [s["node_id"] for s in sections]
    rows = [new_vecs[new_row[n]] if n in new_row else base_vecs[base_row[n]] for n in ids]
    return ids, normalise_rows(np.stack(rows)) if rows else np.zeros((0, 0))


def local_ranks(ids: list[str], vecs: np.ndarray, i: int, k: int) -> dict[str, int]:
    """Rank of each of the k nearest sections to ids[i], ordered as G2 orders them (cosine desc, node_id asc)."""
    sims = vecs @ vecs[i]
    others = sorted(
        (j for j in range(len(ids)) if j != i), key=lambda j: (-round(float(sims[j]), COSINE_DECIMALS), ids[j])
    )
    return {ids[j]: r for r, j in enumerate(others[:k], 1)}


def related_local(
    cfg: Config, base: RunLayout, nodes: dict[str, dict], change: Change, cost: Cost
) -> tuple[list[Edge], np.ndarray, dict[str, int], dict[str, Any]]:
    sections = sections_of(nodes)
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    ids, vecs = _section_vectors(cfg, base, sections, change, cost)
    row = {n: i for i, n in enumerate(ids)}
    rel = cfg.related
    if rel.min_tokens or (rel.load_criterion or "").startswith("cross_top_k"):
        # a local rerank would silently differ from the rebuild it is compared with
        raise SystemExit("local update has no related.min_tokens / cross ranks (decision 88): leave them off here")
    min_t, max_k = min(rel.thresholds), max(rel.top_k)

    kept = [e for e in read_jsonl(base.edges_related) if not ({e["source"], e["target"]} & change.touched)]
    ranks = {c: local_ranks(ids, vecs, row[c], max_k) for c in sorted(change.changed)}
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for c, mine in ranks.items():
        sims = vecs @ vecs[row[c]]
        for x in ids:
            if x == c:
                continue
            cos = round(float(sims[row[x]]), COSINE_DECIMALS)
            theirs = ranks.get(x, {}).get(c)  # an unchanged section keeps its own list: None
            if x not in mine and theirs is None and cos < min_t:
                continue
            a, b = (c, x) if c < x else (x, c)
            rank_of = {c: mine.get(x), x: theirs}  # rank of the other endpoint in each one's list
            pairs[(a, b)] = {
                "source": a,
                "target": b,
                "cosine": cos,
                "rank_source": rank_of[a],
                "rank_target": rank_of[b],
            }
    edges = _rebase(kept, cfg.run_id) + [_related_edge(p, doc_of, cfg.run_id) for p in pairs.values()]
    info = {"base_pairs_kept": len(kept), "pairs_recomputed": len(pairs), "sections_ranked": len(ranks)}
    return edges, vecs, row, info


# ---------------------------------------------------------------- DEPENDS within a document (G3)


def within_local(
    cfg: Config, base: RunLayout, nodes: dict[str, dict], change: Change, client: LLMClient, cost: Cost
) -> tuple[list[Edge], dict[str, Any]]:
    # a removed section's document is a changed document, so its edges go
    kept = [
        e
        for e in read_jsonl(base.edges_depends_within)
        if e["source"] in nodes and nodes[e["source"]]["doc_id"] not in change.changed_docs
    ]
    secs = [s for s in sections_of(nodes) if s["doc_id"] in change.changed_docs]
    pairs = window_pairs(secs, cfg.depends.window)
    prompt = load_prompt(cfg.paths.prompts, cfg.depends.prompt)
    js: list[tuple[Judgement, int]] = [(judge(client, prompt, nodes, a, b), d) for a, b, d in pairs]
    cost.add_llm("g3", [j.llm_call_id for j, _ in js])
    new = [within_edge(j, cfg.run_id, d, cfg.depends.prompt) for j, d in js if j.outcome == "edge"]
    return _rebase(kept, cfg.run_id) + new, {"base_edges_kept": len(kept), "pairs_judged": len(pairs)}


# ---------------------------------------------------------------- DEPENDS across documents (G4)


def cross_local(
    cfg: Config,
    base: RunLayout,
    nodes: dict[str, dict],
    change: Change,
    client: LLMClient,
    cost: Cost,
    vecs: np.ndarray,
    row: dict[str, int],
) -> tuple[list[Edge], list[dict], list[Candidate], dict[str, Any]]:
    sections = sections_of(nodes)
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    # as run_g4: a section under depends.min_tokens gets no def-use call (decision 89)
    todo = [s for s in sections if s["node_id"] in change.changed and s.get("n_tokens", 0) >= cfg.depends.min_tokens]

    # 1. def-use: the base rows of unchanged sections, the LLM (cache) for changed ones
    du_new, stopped, _ = extract_def_use(cfg, client, nodes, todo)
    cost.add_llm("g4_def_use", [r["llm_call_id"] for r in du_new])
    def_use = {
        r["node_id"]: r
        for r in read_jsonl(base.def_use)
        if r["node_id"] in doc_of and r["node_id"] not in change.changed
    }
    def_use.update({r["node_id"]: r for r in du_new})

    # 2-4. candidates of changed sections against definers in the whole corpus
    changed_use = {n: def_use[n] for n in change.changed if n in def_use}
    used, defined = unique_terms(changed_use, "uses"), unique_terms(def_use, "defines")
    near, term_info = term_similarity(cfg, used, defined)
    if used and defined:
        cost.add_texts("g4_terms", used + defined)
    fresh = [
        c
        for c in match_candidates(
            def_use,
            doc_of,
            near,
            cfg.depends.candidates_per_section,
            section_cosine=lambda a, b: float(vecs[row[a]] @ vecs[row[b]]),
            min_idf=cfg.depends.min_term_idf,
        )
        if c.source in change.changed
    ]
    # an unchanged section keeps its list; a removed definer leaves it, a changed one is judged again
    old = [Candidate(**{k: v for k, v in r.items() if k != "pair_id"}) for r in read_jsonl(base.candidates)]
    frozen = [c for c in old if c.source not in change.touched and c.target not in change.removed]
    rejudge = [c for c in frozen if c.target in change.changed]
    candidates = sorted(frozen + fresh, key=lambda c: (c.source, c.target))

    # 5. counterfactual for new and re-judged candidates; the base edges of the rest
    prompt = load_prompt(cfg.paths.prompts, cfg.depends.prompt)
    asked = fresh + rejudge
    js = [judge(client, prompt, nodes, c.source, c.target, matched_term=c.matched_term) for c in asked]
    cost.add_llm("g4_counterfactual", [j.llm_call_id for j in js])
    by_pair = {(c.source, c.target): c for c in asked}
    asked_pairs = set(by_pair)
    kept = [
        e
        for e in read_jsonl(base.edges_depends_cross)
        if not ({e["source"], e["target"]} & change.touched) and (e["source"], e["target"]) not in asked_pairs
    ]
    new = [
        cross_edge(j, by_pair[(j.source, j.target)], cfg.run_id, cfg.depends.prompt) for j in js if j.outcome == "edge"
    ]
    info = {
        "def_use_stopped": stopped,
        "candidates_new": len(fresh),
        "candidates_kept": len(frozen) - len(rejudge),
        "candidates_rejudged": len(rejudge),
        "candidates_dropped": len(old) - len(frozen) - sum(c.source in change.changed for c in old),
        "base_edges_kept": len(kept),
        "term_matching": term_info,
    }
    return _rebase(kept, cfg.run_id) + new, list(def_use.values()), candidates, info


# ---------------------------------------------------------------- run


def run_local_update(
    cfg: Config, base_dir: Path, out_dir: Path, base_cache: Path, known: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Write mode B's files for the nodes in `cfg`'s run folder into `out_dir`; returns the stats.

    `base_dir` holds the base run's G1-G4 files (or B's own output of the previous event), `base_cache` the caches
    as they were before the first upload and `known` the cache keys paid for since (both for the cost only; answers
    and vectors come from `cfg.paths.cache`). `out_dir` gets the nodes and section vectors too, so it can be the
    base of the next event; `stats["cost"]["new_keys"]` are the keys this event paid for."""
    t0 = time.perf_counter()
    base, out = RunLayout(base_dir), RunLayout(out_dir)
    nodes = load_nodes(cfg)
    base_nodes = {n["node_id"]: n for n in read_jsonl(base.nodes)}
    change = diff_sections(base_nodes, nodes)
    cost = Cost(base_cache, known)

    related, vecs, row, rel_info = related_local(cfg, base, nodes, change, cost)
    with LLMClient(cfg) as client:
        within, within_info = within_local(cfg, base, nodes, change, client, cost)
        cross, def_use, candidates, cross_info = cross_local(cfg, base, nodes, change, client, cost, vecs, row)

    out.root.mkdir(parents=True, exist_ok=True)
    np.save(out.embeddings, vecs.astype(np.float32))
    write_json(
        out.embedding_ids,
        {
            **{k: getattr(cfg.embedding, k) for k in VECTOR_KEYS},
            "node_ids": sorted(row, key=row.__getitem__),
            "normalized": True,
        },
    )
    files = {
        out.rel(out.nodes): write_jsonl(out.nodes, list(nodes.values()), None, "node_id"),
        out.rel(out.edges_related): write_jsonl(out.edges_related, related, Edge, "edge_id"),
        out.rel(out.edges_depends_within): write_jsonl(out.edges_depends_within, within, Edge, "edge_id"),
        out.rel(out.edges_depends_cross): write_jsonl(out.edges_depends_cross, cross, Edge, "edge_id"),
        out.rel(out.def_use): write_jsonl(out.def_use, def_use, None, "node_id"),
        out.rel(out.candidates): write_jsonl(
            out.candidates, [c.record() | {"pair_id": f"{c.source}=>{c.target}"} for c in candidates], None, "pair_id"
        ),
    }
    n_sections = len(sections_of(nodes))
    stats = {
        "version": LOCAL_VERSION,
        "run_id": cfg.run_id,
        "sections": n_sections,
        "sections_changed": len(change.changed),
        "sections_removed": len(change.removed),
        "documents_changed": len(change.changed_docs),
        "related": rel_info,
        "depends_within": within_info,
        "depends_cross": cross_info,
        "cross_edges_per_section": round(len(cross) / n_sections, 4) if n_sections else 0.0,
        "cost": cost.summary(cfg),
        "files": files,
        "wall_seconds": round(time.perf_counter() - t0, 2),
    }
    write_json(out.stats("local_update"), stats)
    return stats

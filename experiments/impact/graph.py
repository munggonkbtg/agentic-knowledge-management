"""Graph expansion on top of a base method: does following the graph find impacted sections the base method misses?

The graph is the knowledge base's BEFORE the upload; the incoming document is not in it. It is reached through
seeds: the base method's n best sections. From each seed the expansion walks up to `hops` edges; a section reached
after h hops scores `seed score * decay**h` (best path wins), and keeps its own base score when that is higher.

Base scores are min-max normalised over the candidates first (an unscored candidate counts as 0), so seeds score
at most 1 and the same `decay` means the same for BM25, embed and RRF, whose raw scales differ.

`dest_graph_method` also seeds from the destination page's own sections, when the document replaces a page of the
knowledge base: pages that link to, depend on or resemble the replaced page are reached directly (plan section 8,
option a). New pages have no such sections.

Direction (`impact_adjacency`): an edge says who is reached when a section changes.
- REFERENCES A -> B (A links to B): when B changes, A has to be looked at; walked backwards only.
- DEPENDS A -> B (A depends on B): the same, backwards only.
- RELATED: undirected, both ways.
- CONTAINS between two sections (heading and sub-heading): both ways. Only in edge sets that name it.

Edges come from the base run's files (`cfg.layout`), never from Neo4j. DEPENDS files exist only once G3 / G4 (LLM)
have run; until then the DEPENDS variants are skipped, not an error. `depends_file` reads them from one given file.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from depgraph.core.files import read_jsonl, sha256_file
from depgraph.core.layout import RunLayout
from depgraph.core.runrecord import rel_path
from depgraph.graph.related import Rule
from impact.harness import Method, rank

KINDS = ("REFERENCES", "RELATED", "DEPENDS")
Adjacency = dict[str, frozenset[str]]  # section -> sections to look at when it changes
# candidates -> the sections that changed (graph seeds / LEDGER targets). None: every section that is not a candidate,
# right for the cross-document task only (candidates = all but the destination page).
DestOf = Callable[[Sequence[str]], Collection[str]]


def page_rest(doc_of: dict[str, str]) -> DestOf:
    """`DestOf` of the within-document task: the sections of the candidates' page that are not candidates (the
    trigger). Candidates must be of one page."""
    by_doc: dict[str, set[str]] = defaultdict(set)
    for s, d in doc_of.items():
        by_doc[d].add(s)
    return lambda candidates: by_doc[doc_of[candidates[0]]].difference(candidates) if candidates else ()


def both_ways(adj: Adjacency) -> Adjacency:
    """`adj` with every edge also walked backwards. LEDGER's Alg. 2 takes a target's upstream and downstream units."""
    out: dict[str, set[str]] = defaultdict(set)
    for s, ts in adj.items():
        for t in ts:
            out[s].add(t)
            out[t].add(s)
    return {s: frozenset(t) for s, t in out.items()}


def impact_adjacency(edges: Iterable[dict[str, Any]], kinds: Collection[str]) -> Adjacency:
    """Sections reached from each section over the edge types in `kinds`, walked in the impact direction."""
    out: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        kind, a, b = e["edge_type"], e["source"], e["target"]
        if kind not in kinds or a == b:
            continue
        if kind in ("RELATED", "CONTAINS"):
            out[a].add(b)
            out[b].add(a)
        else:  # REFERENCES, DEPENDS: a -> b, so a change in b reaches a
            out[b].add(a)
    return {s: frozenset(t) for s, t in out.items()}


def read_depends(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """DEPENDS edges of one G3 output file, and what it was. Two forms: edge rows (`edges_depends_within.jsonl`,
    written when G3 ends) or judgement rows (`depends_within_judgements*.jsonl`), of which `outcome` "edge" are edges:
    the rows G3 itself turns into edges. Judgement rows count as partial: G3 may not have judged every pair."""
    rows = read_jsonl(path)
    judged = any("outcome" in r for r in rows)
    if judged:
        edges = [
            {"edge_type": "DEPENDS", "source": r["source"], "target": r["target"]}
            for r in rows
            if r["outcome"] == "edge"
        ]
    else:
        edges = [r for r in rows if r["edge_type"] == "DEPENDS"]
    return edges, {"file": rel_path(path), "sha256": sha256_file(path), "rows": len(rows), "partial": judged}


def load_edges(
    layout: RunLayout, related_rule: Rule, depends_file: Path | None = None
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Edges of the base run by kind, and what was read. RELATED is filtered by `related_rule` (the run's
    `related.load_criterion`, as G5 loads it). A missing DEPENDS file leaves DEPENDS empty; a missing structural or
    RELATED file stops, since G1 / G2 must have run. `depends_file` (`read_depends`) replaces the run's DEPENDS."""
    by_kind: dict[str, list[dict[str, Any]]] = {k: [] for k in KINDS}
    files: dict[str, int | None] = {}

    def read(path: Path, required: bool) -> list[dict[str, Any]]:
        if not path.exists():
            if required:
                raise FileNotFoundError(f"{path} not found: run the base run's G1 and G2 first")
            files[layout.rel(path)] = None
            return []
        rows = read_jsonl(path)
        files[layout.rel(path)] = len(rows)
        return rows

    by_kind["REFERENCES"] = [e for e in read(layout.edges_structural, True) if e["edge_type"] == "REFERENCES"]
    by_kind["RELATED"] = [e for e in read(layout.edges_related, True) if related_rule(e.get("attrs") or e)]
    info: dict[str, Any] = {"files": files}
    if depends_file is not None:
        by_kind["DEPENDS"], info["depends_file"] = read_depends(depends_file)
    else:
        for path in (layout.edges_depends_within, layout.edges_depends_cross):
            by_kind["DEPENDS"] += [e for e in read(path, False) if e["edge_type"] == "DEPENDS"]
    return by_kind, {**info, "edges": {k: len(v) for k, v in by_kind.items()}}


def section_contains(layout: RunLayout, sections: Collection[str]) -> list[dict[str, Any]]:
    """CONTAINS edges with a section at both ends (heading -> sub-heading). Document -> Section edges are left
    out: walked, they would join every section of a page to every other."""
    return [
        e
        for e in read_jsonl(layout.edges_structural)
        if e["edge_type"] == "CONTAINS" and e["source"] in sections and e["target"] in sections
    ]


def shuffled_edges(edges: Sequence[dict[str, Any]], doc_of: dict[str, str], seed: int) -> list[dict[str, Any]]:
    """Random-graph control: the same edges with targets swapped between pairs of edges (10 tries per edge). Every
    node keeps its number of edges out and in, and an edge stays within / across documents as it was; no self-loop,
    no repeated pair. What is lost is which section is tied to which. Give edges of one kind."""
    rng = random.Random(seed)
    pairs = [(e["source"], e["target"]) for e in edges]
    have = set(pairs)

    def cross(a: str, b: str) -> bool:
        return doc_of.get(a) != doc_of.get(b)

    for _ in range(10 * len(pairs) if len(pairs) > 1 else 0):
        i, j = rng.randrange(len(pairs)), rng.randrange(len(pairs))
        (a, b), (c, d) = pairs[i], pairs[j]
        new = [(a, d), (c, b)]
        if a == d or c == b or any(p in have or p[::-1] in have for p in new):
            continue
        if cross(a, d) != cross(a, b) or cross(c, b) != cross(c, d):
            continue
        have.difference_update((pairs[i], pairs[j]))
        have.update(new)
        pairs[i], pairs[j] = new
    return [{**e, "source": a, "target": b} for e, (a, b) in zip(edges, pairs, strict=True)]


def normalise(scores: dict[str, float], candidates: Sequence[str]) -> dict[str, float]:
    """Min-max over the candidates, unscored ones counted as 0; all equal -> every scored candidate 1."""
    vals = [scores.get(c, 0.0) for c in candidates]
    if not vals:
        return {}
    lo, hi = min(vals), max(vals)
    allowed = set(candidates)
    if hi <= lo:
        return {s: 1.0 for s in scores if s in allowed}
    return {s: (v - lo) / (hi - lo) for s, v in scores.items() if s in allowed}


def propagate(
    base: dict[str, float],
    candidates: Sequence[str],
    adj: Adjacency,
    seeds: int,
    hops: int,
    decay: float,
    extra_seeds: dict[str, float] | None = None,
    combine: str = "max",
) -> dict[str, float]:
    """Normalised base scores combined with the best path score from the seeds: the `seeds` best candidates (at
    their normalised score) and `extra_seeds` (at the score given). `combine`: "max" keeps the higher of the two
    (the plan's rule), "sum" adds them, so sections reached from the seeds stay ordered by their own base score.
    Paths may pass through non-candidates (the destination page); the harness drops those from the ranking."""
    if combine not in ("max", "sum"):
        raise ValueError(f"combine must be max or sum, got {combine!r}")
    norm = normalise(base, candidates)
    frontier = {s: norm[s] for s in rank(norm, candidates)[:seeds]}
    for s, w in (extra_seeds or {}).items():
        frontier[s] = max(frontier.get(s, 0.0), w)
    via: dict[str, float] = {}
    for _ in range(hops):
        reached: dict[str, float] = {}
        for s, v in sorted(frontier.items()):
            w = v * decay
            for t in adj.get(s, ()):
                if w > reached.get(t, 0.0):
                    reached[t] = w
        for t, w in reached.items():
            if w > via.get(t, 0.0):
                via[t] = w
        frontier = reached
    if combine == "sum":
        return {t: norm.get(t, 0.0) + via.get(t, 0.0) for t in norm.keys() | via.keys()}
    out = dict(norm)
    for t, w in via.items():
        if w > out.get(t, 0.0):
            out[t] = w
    return out


def graph_method(base: Method, adj: Adjacency, seeds: int, hops: int, decay: float) -> Method:
    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        return propagate(base(query, candidates), candidates, adj, seeds, hops, decay)

    return run


def dest_graph_method(
    base: Method,
    adj: Adjacency,
    sections: Collection[str],
    seeds: int,
    hops: int,
    decay: float,
    weight: float,
    combine: str,
    dest_of: DestOf | None = None,
) -> Method:
    """Graph expansion that also starts from the page the document is uploaded to.

    The harness makes every section except those of the destination page a candidate, so the destination's
    sections are `sections` minus the candidates. Each seeds at `weight`. When the document is a new page the set is
    empty and only the base method's `seeds` best sections seed (with `seeds` 0 the result is the base ranking)."""
    every = frozenset(sections)

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        found = every.difference(candidates) if dest_of is None else dest_of(candidates)
        dest = {s: weight for s in sorted(found)}
        return propagate(base(query, candidates), candidates, adj, seeds, hops, decay, dest, combine)

    return run


# ---------------------------------------------------------------- LEDGER priority (Wang et al., Findings ACL 2026)
# Alg. 2 step 3: a section's priority adds one weight per edge kind that ties it to a target. Their Table 10: any
# weights that keep target > REFERENCES > DEPENDS > RELATED give the same result (within 1 pp); uniform weights
# fall to baseline. CONTAINS is left out: here it ends at Document nodes, which have no text (decision 73).
LEDGER_WEIGHTS: dict[str, float] = {"target": 100.0, "REFERENCES": 50.0, "DEPENDS": 30.0, "RELATED": 10.0}


def _w(target: float, ref: float, dep: float, rel: float) -> dict[str, float]:
    return {"target": target, "REFERENCES": ref, "DEPENDS": dep, "RELATED": rel}


# Table 10's rows (`--ledger-weights`). `scaled` is not `default` here: the added base score (<= 1) ties REL's 1.
LEDGER_PRESETS: dict[str, dict[str, float]] = {
    "default": LEDGER_WEIGHTS,
    "scaled": _w(10, 5, 3, 1),
    "boost_ref": _w(100, 80, 30, 10),
    "boost_dep": _w(100, 50, 45, 10),
    "uniform": _w(25, 25, 25, 25),
}


def ledger_scores(
    base: dict[str, float],
    candidates: Sequence[str],
    adjs: dict[str, Adjacency],
    seeds: int,
    dest: Collection[str] = (),
    weights: dict[str, float] = LEDGER_WEIGHTS,
) -> dict[str, float]:
    """Targets are the sections in `dest` (the page being replaced: the paper's explicit target, step 1) and the
    `seeds` best candidates by base score (the paper's fallback, k = 3). Each section one hop from a target in
    the impact direction (`impact_adjacency`, one per kind in `adjs`) gains that kind's weight once per kind, a target
    gains weights["target"]. The normalised base score (at most 1) is added, so it only breaks ties within a level."""
    norm = normalise(base, candidates)
    targets = sorted(set(rank(norm, candidates)[:seeds]) | set(dest))
    prio = dict.fromkeys(targets, weights["target"])
    for kind, adj in adjs.items():
        for s in {s for t in targets for s in adj.get(t, ())}:
            prio[s] = prio.get(s, 0.0) + weights[kind]
    return {s: prio.get(s, 0.0) + norm.get(s, 0.0) for s in norm.keys() | prio.keys()}


def ledger_method(
    base: Method,
    adjs: dict[str, Adjacency],
    sections: Collection[str],
    seeds: int,
    weights: dict[str, float] = LEDGER_WEIGHTS,
    dest_of: DestOf | None = None,
) -> Method:
    """The destination page's sections are `sections` minus the candidates (as in `dest_graph_method`); a new page
    has none, so only the `seeds` best candidates are targets (with `seeds` 0 the result is the base ranking)."""
    every = frozenset(sections)

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        dest = every.difference(candidates) if dest_of is None else dest_of(candidates)
        return ledger_scores(base(query, candidates), candidates, adjs, seeds, dest, weights)

    return run


# ---------------------------------------------------------------- baselines that are not ours
def ppr_method(
    base: Method,
    adj: Adjacency,
    sections: Collection[str],
    seeds: int,
    dest_of: DestOf | None = None,
    damping: float = 0.5,
    passage_weight: float = 0.05,
    rounds: int = 50,
) -> Method:
    """Personalised PageRank with HippoRAG 2's settings (Gutierrez et al., ICML 2025) on OUR graph: not HippoRAG 2
    itself, which builds its own phrase graph. Restart weights: every candidate at its normalised base score x
    `passage_weight` (their passage nodes), the `seeds` best candidates at their full score and the changed sections
    (`dest_of`) at 1 (their phrase seeds). A step follows an edge of `adj` with probability `damping`; from a
    section without edges the walk restarts. Score = the walk's share of time at the section."""
    nodes = sorted(set(sections) | set(adj) | {t for ts in adj.values() for t in ts})
    at = {s: i for i, s in enumerate(nodes)}
    src = np.array([at[s] for s, ts in sorted(adj.items()) for _ in ts], dtype=np.int64)
    dst = np.array([at[t] for _, ts in sorted(adj.items()) for t in sorted(ts)], dtype=np.int64)
    out_deg = np.bincount(src, minlength=len(nodes))
    step = 1.0 / out_deg[src] if len(src) else np.zeros(0)
    every = frozenset(sections)

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        norm = normalise(base(query, candidates), candidates)
        restart = np.zeros(len(nodes))
        for s, v in norm.items():
            restart[at[s]] = v * passage_weight
        for s in rank(norm, candidates)[:seeds]:
            restart[at[s]] = norm[s]
        for s in every.difference(candidates) if dest_of is None else dest_of(candidates):
            restart[at[s]] = 1.0
        if restart.sum() <= 0:
            return dict(norm)
        restart /= restart.sum()
        p = restart.copy()
        for _ in range(rounds):  # the error shrinks by `damping` each round: 0.5**50 is far below float noise
            moved = np.bincount(dst, weights=p[src] * step, minlength=len(nodes))
            p = (1 - damping) * restart + damping * (moved + p[out_deg == 0].sum() * restart)
        return {s: float(p[at[s]]) for s in candidates if p[at[s]] > 0}

    return run


def nearest_method(order: dict[str, int], dest_of: DestOf) -> Method:
    """Position baseline: the closer a section is to a changed section in page order, the higher. No text, no graph."""

    def run(_query: str, candidates: Sequence[str]) -> dict[str, float]:
        changed = [order[s] for s in dest_of(candidates)]
        return {s: -float(min(abs(order[s] - c) for c in changed)) for s in candidates} if changed else {}

    return run


def random_method(seed: int) -> Method:
    """Chance: a random order of the candidates, the same on every run."""

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        rng = random.Random(f"{seed}|{query}|{len(candidates)}")
        return {s: rng.random() for s in candidates}

    return run


# edge sets reported, by name; a set whose kinds have no edge is skipped
EDGE_SETS: dict[str, tuple[str, ...]] = {
    "REFERENCES": ("REFERENCES",),
    "RELATED": ("RELATED",),
    "REFERENCES+RELATED": ("REFERENCES", "RELATED"),
    "DEPENDS": ("DEPENDS",),
    "REFERENCES+RELATED+DEPENDS": ("REFERENCES", "RELATED", "DEPENDS"),
    # only on request (--edge-sets): the default grid stays the five sets above
    "CONTAINS": ("CONTAINS",),
    "REFERENCES+RELATED+CONTAINS": ("REFERENCES", "RELATED", "CONTAINS"),
}

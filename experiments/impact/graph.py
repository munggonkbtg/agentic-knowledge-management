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

Edges come from the base run's files (`cfg.layout`), never from Neo4j. DEPENDS files exist only once G3 / G4 (LLM)
have run; until then the DEPENDS variants are skipped, not an error.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from pathlib import Path
from typing import Any

from depgraph.core.layout import RunLayout
from depgraph.shared.files import read_jsonl
from depgraph.shared.related import Rule
from impact.harness import Method, rank

KINDS = ("REFERENCES", "RELATED", "DEPENDS")
Adjacency = dict[str, frozenset[str]]  # section -> sections to look at when it changes


def impact_adjacency(edges: Iterable[dict[str, Any]], kinds: Collection[str]) -> Adjacency:
    """Sections reached from each section over the edge types in `kinds`, walked in the impact direction."""
    out: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        kind, a, b = e["edge_type"], e["source"], e["target"]
        if kind not in kinds or a == b:
            continue
        if kind == "RELATED":
            out[a].add(b)
            out[b].add(a)
        else:  # REFERENCES, DEPENDS: a -> b, so a change in b reaches a
            out[b].add(a)
    return {s: frozenset(t) for s, t in out.items()}


def load_edges(layout: RunLayout, related_rule: Rule) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Edges of the base run by kind, and what was read. RELATED is filtered by `related_rule` (the run's
    `related.load_criterion`, as G5 loads it). A missing DEPENDS file leaves DEPENDS empty; a missing structural or
    RELATED file stops, since G1 / G2 must have run."""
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
    for path in (layout.edges_depends_within, layout.edges_depends_cross):
        by_kind["DEPENDS"] += [e for e in read(path, False) if e["edge_type"] == "DEPENDS"]
    return by_kind, {"files": files, "edges": {k: len(v) for k, v in by_kind.items()}}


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
) -> Method:
    """Graph expansion that also starts from the page the document is uploaded to.

    The harness makes every section except those of the destination page a candidate, so the destination's
    sections are `sections` minus the candidates. Each seeds at `weight`. When the document is a new page the set is
    empty and only the base method's `seeds` best sections seed (with `seeds` 0 the result is the base ranking)."""
    every = frozenset(sections)

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        dest = {s: weight for s in sorted(every.difference(candidates))}
        return propagate(base(query, candidates), candidates, adj, seeds, hops, decay, dest, combine)

    return run


# edge sets reported, by name; a set whose kinds have no edge is skipped
EDGE_SETS: dict[str, tuple[str, ...]] = {
    "REFERENCES": ("REFERENCES",),
    "RELATED": ("RELATED",),
    "REFERENCES+RELATED": ("REFERENCES", "RELATED"),
    "DEPENDS": ("DEPENDS",),
    "REFERENCES+RELATED+DEPENDS": ("REFERENCES", "RELATED", "DEPENDS"),
}

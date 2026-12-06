"""G5: load the graph of one run into Neo4j (Aura) and check it.

- Credentials only from .env (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD); never logged or written.
- Python driver, UNWIND in batches of `neo4j.batch_size` (500-1,000). No LOAD CSV.
- Every node and relationship carries `run_id`; before loading, only nodes/relationships of this run_id are deleted.
- RELATED: only edges passing `related.load_criterion` are loaded; all of them stay in edges_related.jsonl.
- The Neo4j version reported by the server is written to runs/<run_id>/config.json.

Nodes get label :DGNode plus :Document or :Section. Relationship types are the edge types.
Outputs: stats/g5_neo4j.json, runs/<run_id>/stats_g5.json.
"""

from __future__ import annotations

import time
from collections import Counter
from pathlib import Path
from typing import Any

from depgraph.config import Config
from depgraph.core.related import check_load_criterion, criteria
from depgraph.errors import CheckFailed, SetupError
from depgraph.infra.jsonl import read_jsonl
from depgraph.infra.neo4j_store import (
    EDGE_TYPES,
    INDEX,
    delete_run,
    edge_row,
    load_credentials,
    load_edges,
    node_row,
    server_version,
)
from depgraph.infra.neo4j_store import load_nodes as load_node_rows
from depgraph.infra.runinfo import now_utc, record_stage
from depgraph.pipeline.common import load_nodes, write_stage_stats

EDGE_FILES = {
    "CONTAINS": ["edges_structural.jsonl"],
    "REFERENCES": ["edges_structural.jsonl"],
    "RELATED": ["edges_related.jsonl"],
    "DEPENDS": ["edges_depends_within.jsonl", "edges_depends_cross.jsonl"],
}
if tuple(EDGE_FILES) != EDGE_TYPES:  # every schema edge type needs its source files, in schema order
    raise RuntimeError(f"EDGE_FILES {tuple(EDGE_FILES)} does not match the schema edge types {EDGE_TYPES}")
BATCH_SIZE_RANGE = (500, 1000)  # decision #2


def select_edges(
    out_dir: Path, load_criterion: str | None, thresholds: list[float], top_k: list[int]
) -> dict[str, list[dict]]:
    """Edges to load, per type, from the run's JSONL files (RELATED filtered by load_criterion)."""
    by_type: dict[str, list[dict]] = {t: [] for t in EDGE_TYPES}
    seen: set[str] = set()
    for etype, files in EDGE_FILES.items():
        for name in files:
            path = out_dir / name
            if not path.exists():
                continue
            for e in read_jsonl(path):
                if e["edge_type"] != etype or e["edge_id"] in seen:
                    continue
                seen.add(e["edge_id"])
                by_type[etype].append(e)
    if load_criterion is None:
        by_type["RELATED"] = []
    else:
        rules = criteria(thresholds, top_k)
        problem = check_load_criterion(load_criterion, rules)
        if problem:
            raise SetupError(problem)
        rule = rules[load_criterion]
        by_type["RELATED"] = [
            e
            for e in by_type["RELATED"]
            if rule(
                {
                    "cosine": e["attrs"]["cosine"],
                    "rank_source": e["attrs"].get("rank_source"),
                    "rank_target": e["attrs"].get("rank_target"),
                }
            )
        ]
    return by_type


# ---------------------------------------------------------------- read-back checks (Cypher)

CHECKS = {
    "nodes_by_label": (
        "MATCH (n:DGNode {run_id: $run_id}) RETURN [l IN labels(n) WHERE l <> 'DGNode'][0] AS k, count(*) AS n"
    ),
    "edges_by_type": "MATCH ()-[r]->() WHERE r.run_id = $run_id RETURN type(r) AS k, count(*) AS n",
    "contains_cycles": (
        "MATCH p = (n:DGNode {run_id: $run_id})-[:CONTAINS*1..30]->(n) "
        "WHERE all(r IN relationships(p) WHERE r.run_id = $run_id) RETURN count(p) AS n"
    ),
    "sections_without_one_parent": (
        "MATCH (s:Section {run_id: $run_id}) "
        "OPTIONAL MATCH (p)-[c:CONTAINS {run_id: $run_id}]->(s) "
        "WITH s, count(c) AS parents WHERE parents <> 1 RETURN count(s) AS n"
    ),
    "depends_without_evidence": (
        "MATCH ()-[r:DEPENDS {run_id: $run_id}]->() "
        "WHERE r.evidence_source IS NULL OR r.evidence_target IS NULL "
        "OR trim(r.evidence_source) = '' OR trim(r.evidence_target) = '' "
        "RETURN count(r) AS n"
    ),
}

EXAMPLE_TARGET = (
    "MATCH (x:Section {run_id: $run_id})-[:DEPENDS {run_id: $run_id}]->(s:Section {run_id: $run_id}) "
    "RETURN s.node_id AS id, count(x) AS n ORDER BY n DESC, id LIMIT 1"
)
EXAMPLE_DEPENDENTS = (
    "MATCH (s:Section {run_id: $run_id, node_id: $node_id}) "
    "OPTIONAL MATCH (d1:Section)-[:DEPENDS {run_id: $run_id}]->(s) "
    "WITH s, collect(DISTINCT d1.node_id) AS direct "
    "OPTIONAL MATCH (d2:Section)-[:DEPENDS {run_id: $run_id}]->(:Section)-[:DEPENDS {run_id: $run_id}]->(s) "
    "WHERE NOT d2.node_id IN direct AND d2 <> s "
    "RETURN direct, collect(DISTINCT d2.node_id) AS two_hop"
)


# ---------------------------------------------------------------- stage


def _single(session: Any, query: str, **params: Any) -> Any:
    record = session.run(query, **params).single()
    if record is None:
        raise CheckFailed(f"STOP: Neo4j returned no row for {query[:40]!r}...")
    return record


def run_g5(cfg: Config) -> dict[str, Any]:
    from neo4j import GraphDatabase
    from neo4j.exceptions import AuthError, ServiceUnavailable

    out = cfg.out_dir
    nodes = list(load_nodes(cfg, error=SetupError).values())
    rel = cfg.related
    edges = select_edges(out, rel.load_criterion, rel.thresholds, rel.top_k)
    expected_nodes = Counter(n["node_type"] for n in nodes)
    expected_edges = {t: len(v) for t, v in edges.items()}
    size = cfg.neo4j.batch_size
    lo, hi = BATCH_SIZE_RANGE
    if not lo <= size <= hi:
        raise SetupError(f"STOP: neo4j.batch_size {size} outside {lo}-{hi}")

    creds = load_credentials(cfg.config_file.parent.parent / ".env")
    if isinstance(creds, list):
        raise SetupError(f"STOP: {', '.join(creds)} not set in .env (see .env.example)")
    uri, auth = creds
    t0 = time.perf_counter()

    with GraphDatabase.driver(uri, auth=auth) as drv:
        try:
            drv.verify_connectivity()
        except AuthError:
            raise SetupError(
                "STOP: Neo4j rejected NEO4J_USERNAME / NEO4J_PASSWORD from .env (Unauthorized). "
                "On Aura the username is 'neo4j' or the instance id; check the downloaded credentials "
                "file and that the instance is running."
            ) from None
        except ServiceUnavailable:
            raise SetupError("STOP: cannot reach NEO4J_URI (instance paused, wrong URI or no network).") from None
        version = server_version(drv)
        with drv.session() as s:
            s.run(INDEX).consume()
            removed = delete_run(s, cfg.run_id)
            t_load = time.perf_counter()
            for label in ("Document", "Section"):
                load_node_rows(s, label, [node_row(n) for n in nodes if n["node_type"] == label], size)
            created: Counter[str] = Counter()
            for etype in EDGE_TYPES:
                created[etype] = load_edges(s, etype, [edge_row(e) for e in edges[etype]], cfg.run_id, size)
            load_s = time.perf_counter() - t_load

            got_nodes = {r["k"]: r["n"] for r in s.run(CHECKS["nodes_by_label"], run_id=cfg.run_id)}
            got_edges = {r["k"]: r["n"] for r in s.run(CHECKS["edges_by_type"], run_id=cfg.run_id)}
            check_vals = {
                k: _single(s, q, run_id=cfg.run_id)["n"]
                for k, q in CHECKS.items()
                if k not in ("nodes_by_label", "edges_by_type")
            }
            example: dict[str, Any] = {}
            top = s.run(EXAMPLE_TARGET, run_id=cfg.run_id).single()
            if top:
                r = _single(s, EXAMPLE_DEPENDENTS, run_id=cfg.run_id, node_id=top["id"])
                example = {
                    "section": top["id"],
                    "direct_dependents": sorted(r["direct"]),
                    "two_hop_dependents": sorted(r["two_hop"]),
                }

    counts_match = {
        "nodes": {k: {"file": expected_nodes.get(k, 0), "neo4j": got_nodes.get(k, 0)} for k in ("Document", "Section")},
        "edges": {
            t: {"file": expected_edges[t], "created": created[t], "neo4j": got_edges.get(t, 0)} for t in EDGE_TYPES
        },
    }
    ok_counts = all(v["file"] == v["neo4j"] for v in counts_match["nodes"].values()) and all(
        v["file"] == v["created"] == v["neo4j"] for v in counts_match["edges"].values()
    )
    checks = {
        "counts_match_files": ok_counts,
        **{k: v for k, v in check_vals.items()},
        "passed": ok_counts and all(v == 0 for v in check_vals.values()),
    }
    stats = {
        "stage": "G5",
        "run_id": cfg.run_id,
        "created_at": now_utc(),
        "measured": "counts read back from Neo4j after loading",
        "neo4j": version,
        "batch_size": size,
        "related_load_criterion": rel.load_criterion,
        "removed_before_load": removed,
        "counts": counts_match,
        "checks": checks,
        "example_dependents_query": example,
        "load_seconds": round(load_s, 1),
        "wall_seconds": round(time.perf_counter() - t0, 1),
    }
    write_stage_stats(cfg, "g5_neo4j", "stats_g5", stats)
    record_stage(cfg, "g5", {"neo4j_server": version, "checks_passed": checks["passed"]})
    if not checks["passed"]:
        raise CheckFailed(f"STOP: Neo4j checks failed; see {cfg.out_dir / 'stats' / 'g5_neo4j.json'}")
    return stats

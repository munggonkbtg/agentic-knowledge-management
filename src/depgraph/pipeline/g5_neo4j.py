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

import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from depgraph.config import Config
from depgraph.infra.jsonl import read_jsonl, write_json
from depgraph.infra.runinfo import now_utc, record_stage
from depgraph.pipeline.g2_related import criteria

NEO4J_KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
EDGE_FILES = {
    "CONTAINS": ["edges_structural.jsonl"],
    "REFERENCES": ["edges_structural.jsonl"],
    "RELATED": ["edges_related.jsonl"],
    "DEPENDS": ["edges_depends_within.jsonl", "edges_depends_cross.jsonl"],
}
EDGE_TYPES = tuple(EDGE_FILES)


class G5Error(SystemExit):
    pass


# ---------------------------------------------------------------- pure helpers (unit-tested)


def _primitive(v: Any) -> bool:
    return (
        v is None
        or isinstance(v, (str, int, float, bool))
        or (isinstance(v, list) and all(isinstance(x, (str, int, float, bool)) for x in v))
    )


def node_row(n: dict) -> dict:
    return {"node_id": n["node_id"], "props": {k: v for k, v in n.items() if _primitive(v)}}


def edge_row(e: dict) -> dict:
    """Flatten an edge to Neo4j properties (maps are not allowed as properties)."""
    props = {
        "edge_id": e["edge_id"],
        "edge_type": e["edge_type"],
        "run_id": e["run_id"],
        "cross_document": e["cross_document"],
        "directed": e["directed"],
        "method": e["method"],
    }
    for k, v in e.get("attrs", {}).items():
        if k in props:
            continue
        if _primitive(v):
            props[k] = v
    return {"source": e["source"], "target": e["target"], "props": props}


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
        if load_criterion not in rules:
            raise G5Error(f"STOP: related.load_criterion {load_criterion!r} is not one of {sorted(rules)}")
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


def batches(rows: list, size: int):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


# ---------------------------------------------------------------- Cypher

INDEX = "CREATE INDEX dgnode_run_node IF NOT EXISTS FOR (n:DGNode) ON (n.run_id, n.node_id)"
DELETE_NODES = "MATCH (n:DGNode) WHERE n.run_id = $run_id WITH n LIMIT $limit DETACH DELETE n RETURN count(n) AS n"
LOAD_NODES = {
    "Document": "UNWIND $rows AS r CREATE (n:DGNode:Document) SET n = r.props",
    "Section": "UNWIND $rows AS r CREATE (n:DGNode:Section) SET n = r.props",
}


def load_edges_query(etype: str) -> str:
    assert etype in EDGE_TYPES  # relationship types cannot be parameters; only these fixed names are used
    return (
        "UNWIND $rows AS r "
        "MATCH (a:DGNode {run_id: $run_id, node_id: r.source}) "
        "MATCH (b:DGNode {run_id: $run_id, node_id: r.target}) "
        f"CREATE (a)-[e:{etype}]->(b) SET e = r.props RETURN count(e) AS n"
    )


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


def _credentials(cfg: Config) -> tuple[str, tuple[str, str]]:
    load_dotenv(cfg.config_file.parent.parent / ".env", override=True)  # .env wins over the shell
    missing = [k for k in NEO4J_KEYS if not os.environ.get(k)]
    if missing:
        raise G5Error(f"STOP: {', '.join(missing)} not set in .env (see .env.example)")
    return os.environ["NEO4J_URI"], (os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"])


def _delete_run(session, run_id: str, limit: int = 5000) -> dict[str, int]:
    """Delete only this run's nodes, in batches; DETACH removes their relationships (all of this run)."""
    removed = 0
    while True:
        n = session.run(DELETE_NODES, run_id=run_id, limit=limit).single()["n"]
        removed += n
        if n == 0:
            return {"nodes": removed}


def run_g5(cfg: Config) -> dict[str, Any]:
    from neo4j import GraphDatabase

    out = cfg.out_dir
    if not (out / "nodes.jsonl").exists():
        raise G5Error("STOP: nodes.jsonl not found; run g1 first")
    nodes = read_jsonl(out / "nodes.jsonl")
    rel = cfg.related
    edges = select_edges(out, rel.load_criterion, rel.thresholds, rel.top_k)
    expected_nodes = Counter(n["node_type"] for n in nodes)
    expected_edges = {t: len(v) for t, v in edges.items()}
    size = cfg.neo4j.batch_size
    if not 500 <= size <= 1000:
        raise G5Error(f"STOP: neo4j.batch_size {size} outside 500-1000")

    uri, auth = _credentials(cfg)
    t0 = time.perf_counter()
    from neo4j.exceptions import AuthError, ServiceUnavailable

    with GraphDatabase.driver(uri, auth=auth) as drv:
        try:
            drv.verify_connectivity()
        except AuthError:
            raise G5Error(
                "STOP: Neo4j rejected NEO4J_USERNAME / NEO4J_PASSWORD from .env (Unauthorized). "
                "On Aura the username is 'neo4j' or the instance id; check the downloaded credentials "
                "file and that the instance is running."
            ) from None
        except ServiceUnavailable:
            raise G5Error("STOP: cannot reach NEO4J_URI (instance paused, wrong URI or no network).") from None
        server = drv.get_server_info()
        comps = drv.execute_query(
            "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition"
        ).records
        version = {
            "agent": server.agent,
            "components": [{"name": r["name"], "versions": r["versions"], "edition": r["edition"]} for r in comps],
        }
        with drv.session() as s:
            s.run(INDEX).consume()
            removed = _delete_run(s, cfg.run_id)
            t_load = time.perf_counter()
            for label in ("Document", "Section"):
                rows = [node_row(n) for n in nodes if n["node_type"] == label]
                for b in batches(rows, size):
                    s.run(LOAD_NODES[label], rows=b).consume()
            created = Counter()
            for etype in EDGE_TYPES:
                rows = [edge_row(e) for e in edges[etype]]
                for b in batches(rows, size):
                    created[etype] += s.run(load_edges_query(etype), rows=b, run_id=cfg.run_id).single()["n"]
            load_s = time.perf_counter() - t_load

            got_nodes = {r["k"]: r["n"] for r in s.run(CHECKS["nodes_by_label"], run_id=cfg.run_id)}
            got_edges = {r["k"]: r["n"] for r in s.run(CHECKS["edges_by_type"], run_id=cfg.run_id)}
            check_vals = {
                k: s.run(q, run_id=cfg.run_id).single()["n"]
                for k, q in CHECKS.items()
                if k not in ("nodes_by_label", "edges_by_type")
            }
            example: dict[str, Any] = {}
            top = s.run(EXAMPLE_TARGET, run_id=cfg.run_id).single()
            if top:
                r = s.run(EXAMPLE_DEPENDENTS, run_id=cfg.run_id, node_id=top["id"]).single()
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
    write_json(out / "stats" / "g5_neo4j.json", stats)
    write_json(cfg.run_dir / "stats_g5.json", stats)
    record_stage(cfg, "g5", {"neo4j_server": version, "checks_passed": checks["passed"]})
    if not checks["passed"]:
        raise G5Error(3)
    return stats

"""Neo4j persistence: credentials from .env, server version, the run-scoped delete and the batched UNWIND loads.

Rules from docs/decisions.md that live here:
- credentials only from `.env` (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD), never logged or written (#1);
- the Python driver with UNWIND batches, no LOAD CSV (#2);
- every node and relationship carries `run_id`, and only this run's nodes are deleted, in batches (#3, #35);
- nodes get `:DGNode` plus `:Document` / `:Section` / `:Passage` / `:Version` (#68, #77); edge `attrs` become
  properties (#34);
- `NEO4J_URI=https://...` talks to the HTTP Query API instead of Bolt (`open_driver`, `neo4j_http`, #76).

The `neo4j` package is imported lazily by callers, so stages that do not talk to Neo4j never load it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, get_args

from dotenv import dotenv_values

from depgraph.clients.neo4j_http import HttpDriver, is_http_uri
from depgraph.graph.schemas import EdgeType

if TYPE_CHECKING:
    from neo4j import ManagedTransaction, Session

NEO4J_KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")
EDGE_TYPES: tuple[str, ...] = get_args(EdgeType)
DELETE_BATCH = 5000  # nodes per DETACH DELETE transaction (decision #35)

T = TypeVar("T")


# ---------------------------------------------------------------- credentials and server


def load_credentials(env_file: Path) -> tuple[str, tuple[str, str]] | list[str]:
    """(uri, (user, password)) from `env_file` (.env wins over the shell), or the list of missing key names.

    Reads the file without touching os.environ (like config.llm_api_key)."""
    file = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    env = {k: file.get(k, os.environ.get(k)) for k in NEO4J_KEYS}
    missing = [k for k in NEO4J_KEYS if not env[k]]
    if missing:
        return missing
    return str(env["NEO4J_URI"]), (str(env["NEO4J_USERNAME"]), str(env["NEO4J_PASSWORD"]))


def open_driver(uri: str, auth: tuple[str, str], **bolt_options: Any) -> Any:
    """A driver for `uri`: the HTTP Query API for http(s):// (decision 76), else the official Bolt driver.

    Both offer what G0 / G5 use: verify_connectivity, get_server_info, execute_query, session()."""
    if is_http_uri(uri):
        return HttpDriver(uri, auth)
    from neo4j import GraphDatabase

    return GraphDatabase.driver(uri, auth=auth, **bolt_options)


def server_version(drv: Any) -> dict[str, Any]:
    """Agent string and dbms.components() of the connected server (recorded in runs/<run_id>/config.json)."""
    info = drv.get_server_info()
    records = drv.execute_query(
        "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition"
    ).records
    return {
        "agent": info.agent,
        "components": [{"name": r["name"], "versions": r["versions"], "edition": r["edition"]} for r in records],
    }


# ---------------------------------------------------------------- rows (pure, unit-tested)


def _primitive(v: Any) -> bool:
    return (
        v is None
        or isinstance(v, (str, int, float, bool))
        or (isinstance(v, list) and all(isinstance(x, (str, int, float, bool)) for x in v))
    )


def node_row(n: dict[str, Any]) -> dict[str, Any]:
    return {"node_id": n["node_id"], "props": {k: v for k, v in n.items() if _primitive(v)}}


def edge_row(e: dict[str, Any]) -> dict[str, Any]:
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


def batches(rows: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


# ---------------------------------------------------------------- Cypher

INDEX = "CREATE INDEX dgnode_run_node IF NOT EXISTS FOR (n:DGNode) ON (n.run_id, n.node_id)"
DELETE_NODES = "MATCH (n:DGNode) WHERE n.run_id = $run_id WITH n LIMIT $limit DETACH DELETE n RETURN count(n) AS n"
LOAD_NODES = {
    "Document": "UNWIND $rows AS r CREATE (n:DGNode:Document) SET n = r.props",
    "Section": "UNWIND $rows AS r CREATE (n:DGNode:Section) SET n = r.props",
    "Passage": "UNWIND $rows AS r CREATE (n:DGNode:Passage) SET n = r.props",
    "Version": "UNWIND $rows AS r CREATE (n:DGNode:Version) SET n = r.props",
}


def load_edges_query(etype: str) -> str:
    """UNWIND query that creates relationships of one type between this run's nodes.

    Relationship types cannot be query parameters, so the type is put into the text; only the fixed schema
    edge types are accepted (an explicit check, not an assert, so it also holds under `python -O`)."""
    if etype not in EDGE_TYPES:
        raise ValueError(f"unknown edge type {etype!r}; expected one of {EDGE_TYPES}")
    return (
        "UNWIND $rows AS r "
        "MATCH (a:DGNode {run_id: $run_id, node_id: r.source}) "
        "MATCH (b:DGNode {run_id: $run_id, node_id: r.target}) "
        f"CREATE (a)-[e:{etype}]->(b) SET e = r.props RETURN count(e) AS n"
    )


# ---------------------------------------------------------------- writes (one managed transaction per batch)


def _single_n(tx: ManagedTransaction, query: str, **params: Any) -> int:
    record = tx.run(query, **params).single()
    if record is None:
        raise RuntimeError("Neo4j returned no row for a count query")
    return int(record["n"])


def _write(tx: ManagedTransaction, query: str, **params: Any) -> None:
    tx.run(query, **params).consume()


def delete_run(session: Session, run_id: str, limit: int = DELETE_BATCH) -> dict[str, int]:
    """Delete only this run's nodes, in batches; DETACH removes their relationships (all of this run)."""
    removed = 0
    while True:
        n = session.execute_write(_single_n, DELETE_NODES, run_id=run_id, limit=limit)
        removed += n
        if n == 0:
            return {"nodes": removed}


def load_nodes(session: Session, label: str, rows: list[dict[str, Any]], size: int) -> None:
    for b in batches(rows, size):
        session.execute_write(_write, LOAD_NODES[label], rows=list(b))


def load_edges(session: Session, etype: str, rows: list[dict[str, Any]], run_id: str, size: int) -> int:
    """Create the relationships; returns how many Neo4j reports as created."""
    query = load_edges_query(etype)
    return sum(session.execute_write(_single_n, query, rows=list(b), run_id=run_id) for b in batches(rows, size))

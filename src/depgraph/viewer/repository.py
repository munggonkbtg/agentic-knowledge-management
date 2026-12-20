"""What the API asks of the graph. Talks to Neo4j only through a `Reader` (db.Database in production, a fake in
tests), and only with the queries in queries.py."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from depgraph.viewer import queries as q
from depgraph.viewer.models import (
    Dependents,
    GraphEdge,
    GraphNode,
    GraphPayload,
    NodeDetail,
    RunInfo,
    SchemaInfo,
    SearchHit,
)
from depgraph.viewer.serialize import degree, props, to_edge, to_node
from depgraph.viewer.settings import Settings

Direction = Literal["out", "in", "both"]


class Reader(Protocol):
    def read(self, query: str, **params: Any) -> list[dict[str, Any]]: ...


class NotFound(LookupError):
    pass


class GraphRepository:
    def __init__(self, reader: Reader, settings: Settings) -> None:
        self._db = reader
        self._s = settings

    # ------------------------------------------------------------ helpers

    def _edges_among(self, run_id: str, ids: list[str], types: list[str]) -> tuple[list[GraphEdge], bool]:
        """The edges among `ids` (at most max_edges), and whether there were more."""
        if not ids:
            return [], False
        cap = self._s.max_edges
        rows = self._db.read(q.EDGES_AMONG, run_id=run_id, ids=ids, types=types, limit=cap + 1)  # +1: was it cut?
        return [to_edge(r["edge"]) for r in rows[:cap]], len(rows) > cap

    def _nodes_by_id(self, run_id: str, ids: list[str]) -> list[GraphNode]:
        if not ids:
            return []
        rows = self._db.read(q.NODES_BY_ID, run_id=run_id, ids=ids, preview=self._s.preview_chars)
        return [to_node(r["node"]) for r in rows]

    # ------------------------------------------------------------ API

    def runs(self) -> list[RunInfo]:
        return [RunInfo(run_id=r["run_id"], nodes=r["nodes"]) for r in self._db.read(q.RUNS)]

    def schema(self, run_id: str) -> SchemaInfo:
        labels = {r["key"]: r["n"] for r in self._db.read(q.SCHEMA_LABELS, run_id=run_id) if r["key"]}
        if not labels:
            raise NotFound(f"run_id {run_id!r} has no nodes in Neo4j")
        types = {r["key"]: r["n"] for r in self._db.read(q.SCHEMA_TYPES, run_id=run_id)}
        return SchemaInfo(run_id=run_id, labels=labels, types=types)

    def overview(self, run_id: str, labels: list[str], types: list[str], limit: int) -> GraphPayload:
        """The whole run when it has at most `limit` matching nodes; otherwise its Documents (up to `limit`), so a
        large run opens as a map of pages that the user expands or searches."""
        total = int(self._db.read(q.COUNT_NODES, run_id=run_id, labels=labels)[0]["n"])
        use = labels
        if total > limit and "Document" in labels:
            use = ["Document"]
        rows = self._db.read(q.NODES, run_id=run_id, labels=use, limit=limit, preview=self._s.preview_chars)
        nodes = [to_node(r["node"]) for r in rows]
        edges, cut = self._edges_among(run_id, [n.id for n in nodes], types)
        return GraphPayload(
            nodes=nodes, edges=edges, truncated=len(nodes) < total, total_nodes=total, edges_truncated=cut
        )

    def search(self, run_id: str, text: str, limit: int) -> list[SearchHit]:
        rows = self._db.read(q.SEARCH, run_id=run_id, q=text.lower(), limit=limit, preview=self._s.preview_chars)
        return [SearchHit(node=to_node(r["node"]), matched=r["matched"]) for r in rows]

    def node(self, run_id: str, node_id: str) -> NodeDetail:
        rows = self._db.read(q.NODE_DETAIL, run_id=run_id, node_id=node_id, preview=self._s.preview_chars)
        if not rows:
            raise NotFound(f"node {node_id!r} not found in run {run_id!r}")
        r = rows[0]
        return NodeDetail(node=to_node(r["node"]), properties=props(r["props"]), degree=degree(r["degree"]))

    def neighbours(
        self, run_id: str, node_id: str, labels: list[str], types: list[str], direction: Direction, limit: int
    ) -> GraphPayload:
        """The node, up to `limit` neighbours over `types`, and every edge (of `types`) among them."""
        centre = self._nodes_by_id(run_id, [node_id])
        if not centre:
            raise NotFound(f"node {node_id!r} not found in run {run_id!r}")
        rows = self._db.read(
            q.NEIGHBOURS[direction],
            run_id=run_id,
            node_id=node_id,
            labels=labels,
            types=types,
            limit=limit + 1,  # one extra row tells whether the list was cut
            preview=self._s.preview_chars,
        )
        truncated = len(rows) > limit
        nodes = {centre[0].id: centre[0]}
        for r in rows[:limit]:
            n = to_node(r["node"])
            nodes.setdefault(n.id, n)
        edges, cut = self._edges_among(run_id, list(nodes), types)
        return GraphPayload(nodes=list(nodes.values()), edges=edges, truncated=truncated, edges_truncated=cut)

    def dependents(self, run_id: str, node_id: str) -> Dependents:
        if not self._nodes_by_id(run_id, [node_id]):
            raise NotFound(f"node {node_id!r} not found in run {run_id!r}")
        rows = self._db.read(q.DEPENDENTS, run_id=run_id, node_id=node_id)
        direct = sorted(rows[0]["direct"]) if rows else []
        two_hop = sorted(rows[0]["two_hop"]) if rows else []
        ids = [node_id, *direct, *two_hop]
        edges, cut = self._edges_among(run_id, ids, ["DEPENDS"])
        graph = GraphPayload(nodes=self._nodes_by_id(run_id, ids), edges=edges, edges_truncated=cut)
        return Dependents(node_id=node_id, direct=direct, two_hop=two_hop, graph=graph)

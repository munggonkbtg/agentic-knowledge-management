"""Every Cypher query the viewer runs. All are fixed text with parameters, read-only, and scoped by `$run_id`.

User input never becomes query text: relationship types and labels arrive as parameters (`type(r) IN $types`) after
`validate_types` / `validate_labels`, and the only text choice (`NEIGHBOURS[direction]`) is a lookup in a fixed dict.
tests/viz/test_queries.py checks that no query contains a write clause.
"""

from __future__ import annotations

from depgraph.shared.neo4j_store import EDGE_TYPES

NODE_LABELS: tuple[str, ...] = ("Document", "Section", "Passage", "Version")
# /api/graph without `labels`: Passages (decision 68) would crowd a page-and-section map and push a mid-sized run
# over the overview cap; they are loaded by asking for the label or by expanding a section. Versions (decision 77)
# likewise, by expanding a document
OVERVIEW_LABELS: tuple[str, ...] = ("Document", "Section")

# light node map for graph payloads: no full text, only a preview
_NODE = (
    "{{.node_id, .node_type, .doc_id, .heading_path, .order, .n_tokens, "
    "preview: left(coalesce({v}.text, ''), $preview)}}"
)


def node_map(var: str) -> str:
    return var + " " + _NODE.format(v=var)


def edge_map(var: str) -> str:
    return (
        f"{{id: coalesce({var}.edge_id, elementId({var})), type: type({var}), "
        f"source: startNode({var}).node_id, target: endNode({var}).node_id, props: properties({var})}}"
    )


RUNS = "MATCH (n:DGNode) WHERE n.run_id IS NOT NULL RETURN n.run_id AS run_id, count(n) AS nodes ORDER BY run_id"

SCHEMA_LABELS = "MATCH (n:DGNode {run_id: $run_id}) RETURN n.node_type AS key, count(n) AS n ORDER BY key"
SCHEMA_TYPES = (
    "MATCH (:DGNode {run_id: $run_id})-[r]->(:DGNode {run_id: $run_id}) "
    "RETURN type(r) AS key, count(r) AS n ORDER BY key"
)

COUNT_NODES = "MATCH (n:DGNode {run_id: $run_id}) WHERE n.node_type IN $labels RETURN count(n) AS n"

NODES = (
    "MATCH (n:DGNode {run_id: $run_id}) WHERE n.node_type IN $labels "
    f"RETURN {node_map('n')} AS node ORDER BY n.node_type, n.doc_id, n.order, n.node_id LIMIT $limit"
)

NODES_BY_ID = (
    f"MATCH (n:DGNode {{run_id: $run_id}}) WHERE n.node_id IN $ids RETURN {node_map('n')} AS node ORDER BY n.node_id"
)

EDGES_AMONG = (
    "MATCH (a:DGNode {run_id: $run_id})-[r]->(b:DGNode {run_id: $run_id}) "
    "WHERE a.node_id IN $ids AND b.node_id IN $ids AND type(r) IN $types "
    f"RETURN {edge_map('r')} AS edge ORDER BY type(r), a.node_id, b.node_id LIMIT $limit"
)

# Passages are left out: a passage's text is part of its section's text, so the section is found instead;
# Versions too: they carry the document's title and id, so the document is found instead
SEARCH = (
    "MATCH (n:DGNode {run_id: $run_id}) WHERE NOT n.node_type IN ['Passage', 'Version'] "
    "WITH n, any(h IN coalesce(n.heading_path, []) WHERE toLower(h) CONTAINS $q) AS in_heading, "
    "toLower(n.node_id) CONTAINS $q AS in_id "
    "WHERE in_heading OR in_id OR toLower(coalesce(n.text, '')) CONTAINS $q "
    "WITH n, CASE WHEN in_heading THEN 'heading' WHEN in_id THEN 'id' ELSE 'text' END AS matched "
    f"RETURN {node_map('n')} AS node, matched "
    "ORDER BY CASE matched WHEN 'heading' THEN 0 WHEN 'id' THEN 1 ELSE 2 END, n.node_type, n.node_id LIMIT $limit"
)

NODE_DETAIL = (
    "MATCH (n:DGNode {run_id: $run_id, node_id: $node_id}) "
    "OPTIONAL MATCH (n)-[r]-(:DGNode {run_id: $run_id}) "
    "WITH n, type(r) AS t, count(r) AS c "
    f"RETURN {node_map('n')} AS node, properties(n) AS props, "
    "collect(CASE WHEN t IS NULL THEN NULL ELSE [t, c] END) AS degree"
)

_NEIGHBOUR_TAIL = (
    "WHERE type(r) IN $types AND m.node_type IN $labels "
    f"RETURN {node_map('m')} AS node, {edge_map('r')} AS edge "
    "ORDER BY type(r), m.node_id LIMIT $limit"
)
NEIGHBOURS: dict[str, str] = {
    "out": "MATCH (c:DGNode {run_id: $run_id, node_id: $node_id})-[r]->(m:DGNode {run_id: $run_id}) " + _NEIGHBOUR_TAIL,
    "in": "MATCH (c:DGNode {run_id: $run_id, node_id: $node_id})<-[r]-(m:DGNode {run_id: $run_id}) " + _NEIGHBOUR_TAIL,
    "both": "MATCH (c:DGNode {run_id: $run_id, node_id: $node_id})-[r]-(m:DGNode {run_id: $run_id}) " + _NEIGHBOUR_TAIL,
}

# same idea as G5's EXAMPLE_DEPENDENTS: who depends on this section directly, and through one more DEPENDS hop
DEPENDENTS = (
    "MATCH (s:DGNode {run_id: $run_id, node_id: $node_id}) "
    "OPTIONAL MATCH (d1:DGNode {run_id: $run_id})-[:DEPENDS]->(s) "
    "WITH s, collect(DISTINCT d1.node_id) AS direct "
    "OPTIONAL MATCH (d2:DGNode {run_id: $run_id})-[:DEPENDS]->(:DGNode {run_id: $run_id})-[:DEPENDS]->(s) "
    "WHERE NOT d2.node_id IN direct AND d2 <> s "
    "RETURN direct, collect(DISTINCT d2.node_id) AS two_hop"
)

ALL_QUERIES: tuple[str, ...] = (
    RUNS,
    SCHEMA_LABELS,
    SCHEMA_TYPES,
    COUNT_NODES,
    NODES,
    NODES_BY_ID,
    EDGES_AMONG,
    SEARCH,
    NODE_DETAIL,
    DEPENDENTS,
    *NEIGHBOURS.values(),
)


class InvalidFilter(ValueError):
    """A relationship type or label that is not in the graph schema."""


def _validate(values: list[str] | None, allowed: tuple[str, ...], what: str) -> list[str]:
    if not values:
        return list(allowed)
    bad = sorted(set(values) - set(allowed))
    if bad:
        raise InvalidFilter(f"unknown {what} {bad}; expected some of {list(allowed)}")
    return [v for v in allowed if v in values]  # schema order, no duplicates


def validate_types(types: list[str] | None) -> list[str]:
    """The requested relationship types (all when none is given); InvalidFilter for a type outside EDGE_TYPES."""
    return _validate(types, EDGE_TYPES, "relationship type")


def validate_labels(labels: list[str] | None) -> list[str]:
    return _validate(labels, NODE_LABELS, "node label")


def overview_labels(labels: list[str] | None) -> list[str]:
    """Labels for the overview: the requested ones, else OVERVIEW_LABELS (no Passages)."""
    return validate_labels(labels) if labels else list(OVERVIEW_LABELS)

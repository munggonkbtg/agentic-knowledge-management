"""Rows from queries.py -> API models. Pure functions (unit-tested without Neo4j)."""

from __future__ import annotations

import math
from typing import Any

from depgraph.viewer.models import GraphEdge, GraphNode

_SKIP_EDGE_PROPS = ("edge_id", "edge_type", "run_id")  # already in the edge itself or the same for the whole run


def _json_safe(v: Any) -> Any:
    """Neo4j values the JSON encoder cannot write (NaN / inf floats, temporal types) as plain values or strings."""
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, list):
        return [_json_safe(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def props(d: dict[str, Any] | None, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    return {k: _json_safe(v) for k, v in sorted((d or {}).items()) if k not in skip}


def to_node(m: dict[str, Any]) -> GraphNode:
    path = [str(h) for h in (m.get("heading_path") or [])]
    node_id = str(m["node_id"])
    label = str(m.get("node_type") or "Node")
    title = path[-1] if path else node_id
    if label == "Passage":  # passages share their section's heading path; the order tells them apart
        title = f"psg{m.get('order')} · {title}"
    elif label == "Version":  # heading_path is [title of the document in that version]
        title = f"v{m.get('order')} · {title}"
    return GraphNode(
        id=node_id,
        label=label,
        doc_id=m.get("doc_id"),
        title=title,
        heading_path=path,
        order=m.get("order"),
        n_tokens=m.get("n_tokens"),
        preview=m.get("preview") or "",
    )


def to_edge(m: dict[str, Any]) -> GraphEdge:
    return GraphEdge(
        id=str(m["id"]),
        type=str(m["type"]),
        source=str(m["source"]),
        target=str(m["target"]),
        props=props(m.get("props"), _SKIP_EDGE_PROPS),
    )


def degree(pairs: list[list[Any]] | None) -> dict[str, int]:
    return {str(t): int(c) for t, c in sorted(pairs or [])}

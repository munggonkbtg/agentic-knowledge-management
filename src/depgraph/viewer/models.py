"""API response shapes. web/src/api/types.ts mirrors these; change both together."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    id: str
    label: str  # Document | Section | Passage | Version (the node_type property, which equals the Neo4j label)
    doc_id: str | None = None
    title: str  # last heading of heading_path, or the id
    heading_path: list[str] = Field(default_factory=list)
    order: int | None = None
    n_tokens: int | None = None
    preview: str = ""


class GraphEdge(BaseModel):
    id: str
    type: str
    source: str
    target: str
    props: dict[str, Any] = Field(default_factory=dict)


class GraphPayload(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool = False  # True when the node set was capped; the client can search / expand for the rest
    total_nodes: int | None = None  # nodes matching the request before the cap (overview only)
    edges_truncated: bool = False  # True when the edges among the nodes were capped (settings.max_edges)


class RunInfo(BaseModel):
    run_id: str
    nodes: int


class SchemaInfo(BaseModel):
    run_id: str
    labels: dict[str, int]
    types: dict[str, int]


class SearchHit(BaseModel):
    node: GraphNode
    matched: Literal["heading", "id", "text"]


class NodeDetail(BaseModel):
    node: GraphNode
    properties: dict[str, Any]
    degree: dict[str, int]


class Dependents(BaseModel):
    node_id: str
    direct: list[str]
    two_hop: list[str]
    graph: GraphPayload
    complete: bool | None = None  # False: DEPENDS edges may be missing now; None: this server cannot tell
    reason: str | None = None  # why `complete` is not True


class Capabilities(BaseModel):
    max_nodes: int  # the largest `limit` a request may ask for (DEPGRAPH_VIZ_MAX_NODES)
    uploads: bool  # the upload routes are on (DEPGRAPH_VIZ_UPLOAD_CONFIG, upload.enabled, loopback host)
    limits: dict[str, float] | None = None
    kb_state: str | None = None  # in_sync | updating | depends_pending | stale
    pending_sections: int = 0  # sections waiting for the DEPENDS round
    run_id: str | None = None  # the run the uploads change
    docs_dir: str | None = None  # the dataset's documents folder (dataset.yaml docs_dir); upload paths are under it


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    neo4j: bool

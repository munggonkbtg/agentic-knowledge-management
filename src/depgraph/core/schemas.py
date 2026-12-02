"""Pydantic schemas for every file this pilot writes (docs/pilot_plan.md, "รูปแบบไฟล์")."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from depgraph.core.hashing import sha256_text

NodeType = Literal["Document", "Section"]
EdgeType = Literal["CONTAINS", "REFERENCES", "RELATED", "DEPENDS"]


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: NodeType
    doc_id: str
    heading_path: list[str]
    order: int = Field(ge=0)
    text: str
    content_hash: str
    n_tokens: int = Field(ge=0)
    truncated_for_embedding: bool
    parent_id: str | None = None
    run_id: str


def edge_id(edge_type: str, source: str, target: str) -> str:
    return sha256_text(f"{edge_type}|{source}|{target}")


class ReferencesAttrs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    count: int = Field(ge=1)
    source_unit_ids: list[str]
    dataset_edge_ids: list[str]
    target_kind: Literal["document", "section", "block"]


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str
    edge_type: EdgeType
    source: str
    target: str
    cross_document: bool
    directed: bool = True
    method: str
    run_id: str
    attrs: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> Edge:
        if self.edge_id != edge_id(self.edge_type, self.source, self.target):
            raise ValueError("edge_id must be sha256(type|source|target)")
        if self.edge_type == "CONTAINS" and self.attrs:
            raise ValueError("CONTAINS has no attrs")
        if self.edge_type == "REFERENCES":
            ReferencesAttrs.model_validate(self.attrs)
        if self.edge_type == "RELATED" and (self.directed or not self.source < self.target):
            raise ValueError("RELATED is undirected and stored once with source < target")
        if self.edge_type == "DEPENDS" and not self.attrs.get("evidence_source"):
            raise ValueError("DEPENDS needs evidence")
        return self


class OutOfScopeLink(BaseModel):
    """A dataset REFERENCES link whose target lies outside scope.doc_prefix; kept out of the graph."""

    model_config = ConfigDict(extra="forbid")

    dataset_edge_id: str
    source_unit_id: str
    source_section: str
    target: str
    target_doc_id: str
    run_id: str

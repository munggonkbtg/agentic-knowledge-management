"""Pydantic schemas for every file this pilot writes (docs/pilot_plan.md, "รูปแบบไฟล์")."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from depgraph.shared.files import sha256_text

NodeType = Literal["Document", "Section"]
EdgeType = Literal["CONTAINS", "REFERENCES", "RELATED", "DEPENDS", "NEXT_PASSAGE"]  # order = neo4j_store.EDGE_TYPES


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: NodeType
    doc_id: str
    heading_path: list[str]
    order: int = Field(ge=0)
    # Section: its own text (heading line + its blocks). Document: None, the page is not stored (decision 73); its
    # content_hash and n_tokens still describe the masked page, so a changed page is still detected
    text: str | None
    content_hash: str
    n_tokens: int = Field(ge=0)
    truncated_for_embedding: bool
    parent_id: str | None = None
    run_id: str

    @model_validator(mode="after")
    def _text_by_type(self) -> Node:
        if (self.text is None) != (self.node_type == "Document"):
            raise ValueError("a Document node stores no text; a Section node must")
        return self


class Passage(BaseModel):
    """A piece of one section's own text, sized for the embedding model (passages.jsonl; docs/passage_plan.md).

    Kept apart from `Node`: it has no `truncated_for_embedding` (it fits by construction) and carries the block
    ids it was packed from. The id depends on the order in the section, so compare passages by `content_hash`."""

    model_config = ConfigDict(extra="forbid")

    node_id: str  # <section_id>#psg<k>, k from 1
    node_type: Literal["Passage"] = "Passage"
    doc_id: str
    parent_id: str  # the Section
    heading_path: list[str]
    order: int = Field(ge=1)
    text: str
    content_hash: str
    n_tokens: int = Field(ge=0)  # dataset tokenizer (tiktoken), on `text`
    n_tokens_embed: int = Field(ge=0)  # what the embedding model sees: prefix, heading path, special tokens
    unit_ids: list[str] = Field(min_length=1)
    split_block: bool
    passage_version: str
    run_id: str

    @model_validator(mode="after")
    def _check(self) -> Passage:
        if self.node_id != f"{self.parent_id}#psg{self.order}":
            raise ValueError("Passage node_id must be <parent_id>#psg<order>")
        if self.content_hash != sha256_text(self.text):
            raise ValueError("content_hash must be sha256(text)")
        return self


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
        if self.edge_type in ("CONTAINS", "NEXT_PASSAGE") and self.attrs:
            raise ValueError(f"{self.edge_type} has no attrs")
        if self.edge_type == "REFERENCES":
            ReferencesAttrs.model_validate(self.attrs)
        if self.edge_type == "RELATED" and (self.directed or not self.source < self.target):
            raise ValueError("RELATED is undirected and stored once with source < target")
        if self.edge_type == "DEPENDS" and not self.attrs.get("evidence_source"):
            raise ValueError("DEPENDS needs evidence")
        return self


class OutOfScopeLink(BaseModel):
    """A corpus REFERENCES link whose target lies outside the run's scope; kept out of the graph."""

    model_config = ConfigDict(extra="forbid")

    dataset_edge_id: str
    source_unit_id: str
    source_section: str
    target: str
    target_doc_id: str
    run_id: str

"""Pydantic schemas for every file this pilot writes (docs/pilot_plan.md, "รูปแบบไฟล์")."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from depgraph.shared.files import sha256_text

NodeType = Literal["Document", "Section"]
# order = neo4j_store.EDGE_TYPES; new types are appended (decisions 70, 77)
EdgeType = Literal["CONTAINS", "REFERENCES", "RELATED", "DEPENDS", "NEXT_PASSAGE", "HAS_VERSION", "SUPERSEDES"]
UploadAs = Literal["initial", "new_knowledge", "existing_knowledge_update"]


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
    n_tokens: int = Field(ge=0)  # embedding tokenizer, the (masked) text alone, no special tokens (decision 86)
    # Section: tokens G2 encodes (embedding.prefix + text + special tokens). Document: None, never embedded
    n_tokens_embed: int | None = Field(default=None, ge=0)
    truncated_for_embedding: bool  # Section: n_tokens_embed > embedding.max_tokens
    parent_id: str | None = None
    run_id: str

    @model_validator(mode="after")
    def _text_by_type(self) -> Node:
        if (self.text is None) != (self.node_type == "Document"):
            raise ValueError("a Document node stores no text; a Section node must")
        if (self.n_tokens_embed is None) != (self.node_type == "Document"):
            raise ValueError("a Section node has n_tokens_embed; a Document node has none")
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
    n_tokens: int = Field(ge=0)  # embedding tokenizer, `text` alone, no special tokens (decision 86)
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


OPTIONAL_RECORD_FIELDS = (
    "note",
    "purged_at",
    "purge_reason",
    "purged_by_job",
    "deleted_at",
    "deleted_by_job",
    "delete_reason",
    "replaced_by",
)


class VersionRecord(BaseModel):
    """One stored version of a document, as `depgraph-upload` writes it to the dataset's versions.jsonl
    (`dataset.versions`; decision 77, docs/upload_plan.md 4.2)."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    heading_path: list[str]  # [title of the document] in that version, so the viewer can name it
    order: int = Field(ge=1)  # version number, from 1
    content_hash: str  # sha256 of the file's bytes (the value in the corpus manifest's `inputs`)
    created_at: str  # UTC time of the commit
    job_id: str | None = None  # the upload job; None for the versions made by `depgraph-upload init`
    upload_as: UploadAs  # what the uploader said
    detected_as: UploadAs  # what path and sha256 suggested
    is_current: bool  # the version in docs/ now
    history_path: str | None = None  # the file under data/_kb/history/; None for the current version
    sections_added: list[str] = Field(default_factory=list)
    sections_changed: list[str] = Field(default_factory=list)
    sections_removed: list[str] = Field(default_factory=list)
    version_schema: str
    note: str | None = None  # e.g. a sensitive-data override's reason (decision 97)
    # a purge (decision 101): the stored bytes are gone; flat fields so the Version node keeps Neo4j-safe properties
    purged_at: str | None = None
    purge_reason: str | None = None
    purged_by_job: str | None = None
    # a delete (decision 117): the last version of a document removed from docs/; its bytes stay in history/
    deleted_at: str | None = None
    deleted_by_job: str | None = None
    delete_reason: str | None = None
    replaced_by: str | None = None  # a path under docs/

    @model_serializer(mode="wrap")
    def _drop_empty_optional(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # left out of the JSON when None: existing versions files and G1 outputs stay byte-identical
        d: dict[str, Any] = handler(self)
        for k in OPTIONAL_RECORD_FIELDS:
            if d.get(k) is None:
                d.pop(k, None)
        return d

    @model_validator(mode="after")
    def _current_has_no_history(self) -> VersionRecord:
        if self.is_current != (self.history_path is None):
            raise ValueError("the current version has no history_path; every older version has one")
        if self.is_current and self.purged_at:
            raise ValueError("the current version cannot be purged")
        if self.is_current and self.deleted_at:
            raise ValueError("a deleted version cannot be the current one")
        return self


class Version(VersionRecord):
    """A Version node (versions.jsonl of a run, written by G1): a VersionRecord of an in-scope document."""

    node_id: str  # <doc_id>@v<order, 4 digits>
    node_type: Literal["Version"] = "Version"
    run_id: str

    @model_validator(mode="after")
    def _id(self) -> Version:
        if self.node_id != version_id(self.doc_id, self.order):
            raise ValueError("Version node_id must be <doc_id>@v<order:04d>")
        return self


def version_id(doc_id: str, order: int) -> str:
    return f"{doc_id}@v{order:04d}"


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
        if self.edge_type in ("CONTAINS", "NEXT_PASSAGE", "HAS_VERSION", "SUPERSEDES") and self.attrs:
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

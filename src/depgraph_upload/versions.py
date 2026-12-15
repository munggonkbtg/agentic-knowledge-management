"""The dataset's versions file (`dataset.versions`, normally data/_kb/versions.jsonl): read, write, `init`, and the
records a commit adds (decision 77, docs/upload_plan.md 4.2). G1 turns it into Version nodes.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from depgraph.core.errors import SetupError
from depgraph.shared.files import iter_jsonl
from depgraph.shared.schemas import UploadAs, VersionRecord
from depgraph.shared.versions import VERSION_SCHEMA, load_version_records
from depgraph_upload.store import Detected, KBPaths, UploadRejected, docs_sha256, stage_bytes


def write_records(path: Path, records: Sequence[VersionRecord]) -> None:
    """Sorted by (doc_id, order), one JSON object per line, written atomically."""
    rows = sorted(records, key=lambda r: (r.doc_id, r.order))
    text = "".join(json.dumps(r.model_dump(mode="json"), ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    stage_bytes(path, text.encode("utf-8"))


def current_by_doc(records: Sequence[VersionRecord]) -> dict[str, VersionRecord]:
    return {r.doc_id: r for r in records if r.is_current}


def init_records(corpus_dir: Path, docs_inputs: Mapping[str, str], created_at: str) -> list[VersionRecord]:
    """Version 1 (`upload_as: initial`) of every document in the corpus at `corpus_dir` (the run's G0 output).

    `docs_inputs` is the sha256 of every file in docs/ now; it must equal the corpus manifest's `inputs`, else the
    corpus is stale (run g0 first) and the versions would not match the files."""
    manifest = json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))
    inputs: dict[str, str] = manifest["inputs"]
    if dict(docs_inputs) != inputs:
        raise SetupError("STOP: docs/ differs from the run's corpus; run `depgraph g0` first, then init again")
    prefix: str = manifest["dataset"]["spec"]["id_prefix"]
    titles = {
        u["doc_id"]: u["heading_path"][:1]
        for u in iter_jsonl(corpus_dir / "units.jsonl")
        if u["unit_type"] == "document"
    }
    return [
        VersionRecord(
            doc_id=doc_id,
            heading_path=title,
            order=1,
            content_hash=inputs[doc_id.removeprefix(prefix)],
            created_at=created_at,
            job_id=None,
            upload_as="initial",
            detected_as="initial",
            is_current=True,
            history_path=None,
            version_schema=VERSION_SCHEMA,
        )
        for doc_id, title in sorted(titles.items())
    ]


def init(kb: KBPaths, corpus_dir: Path, created_at: str) -> int:
    """Write version 1 of every document (`depgraph-upload init`); refused when versions already exist."""
    if load_version_records(kb.versions):
        raise UploadRejected(f"{kb.versions} already has versions; init runs once per knowledge base", status=409)
    records = init_records(corpus_dir, docs_sha256(kb.docs), created_at)
    write_records(kb.versions, records)
    return len(records)


class VersionChange(BaseModel):
    """One committed file, as the versions file needs it."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    title: list[str]
    content_hash: str
    upload_as: UploadAs
    detected_as: Detected
    previous_history_path: str | None = None  # where the replaced version now lives (None for a new document)
    sections_added: list[str] = Field(default_factory=list)
    sections_changed: list[str] = Field(default_factory=list)
    sections_removed: list[str] = Field(default_factory=list)
    note: str | None = None


def add_versions(
    records: Sequence[VersionRecord], changes: Sequence[VersionChange], job_id: str, created_at: str
) -> list[VersionRecord]:
    """The records after a commit: each change becomes the next version of its document and the current one; the
    version it replaces gets `is_current: false` and its `history_path`."""
    out = [r.model_copy() for r in records]
    for ch in changes:
        mine = [r for r in out if r.doc_id == ch.doc_id]
        cur = [r for r in mine if r.is_current]
        if cur:
            if ch.previous_history_path is None:
                raise UploadRejected(f"{ch.doc_id}: the replaced version needs a history path", status=409)
            old = cur[0]
            out[out.index(old)] = old.model_copy(update={"is_current": False, "history_path": ch.previous_history_path})
        elif mine and not max(mine, key=lambda r: r.order).deleted_at:  # after a delete: the next number (117)
            raise UploadRejected(f"{ch.doc_id}: has versions but none is current", status=409)
        out.append(
            VersionRecord(
                doc_id=ch.doc_id,
                heading_path=ch.title,
                order=max((r.order for r in mine), default=0) + 1,
                content_hash=ch.content_hash,
                created_at=created_at,
                job_id=job_id,
                upload_as=ch.upload_as,
                detected_as=ch.detected_as,
                is_current=True,
                history_path=None,
                sections_added=ch.sections_added,
                sections_changed=ch.sections_changed,
                sections_removed=ch.sections_removed,
                note=ch.note,
                version_schema=VERSION_SCHEMA,
            )
        )
    return sorted(out, key=lambda r: (r.doc_id, r.order))


class VersionDelete(BaseModel):
    """One document removed from docs/ (decision 117)."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    history_path: str  # where its last version now lives
    reason: str
    replaced_by: str | None = None


def delete_versions(
    records: Sequence[VersionRecord], deletes: Sequence[VersionDelete], job_id: str, deleted_at: str
) -> list[VersionRecord]:
    """The records after a commit that deletes documents: each one's current version is no longer current and says
    when, by which job and why it was deleted; no record is added."""
    out = list(records)
    for d in deletes:
        i = next((i for i, r in enumerate(out) if r.doc_id == d.doc_id and r.is_current), None)
        if i is None:
            raise UploadRejected(f"{d.doc_id}: no current version to delete", status=409)
        out[i] = out[i].model_copy(
            update={"is_current": False, "history_path": d.history_path, "deleted_at": deleted_at,
                    "deleted_by_job": job_id, "delete_reason": d.reason, "replaced_by": d.replaced_by}
        )  # fmt: skip
    return out

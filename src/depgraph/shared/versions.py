"""Version nodes: one per stored version of a document (decision 77, docs/upload_plan.md 4.2).

The dataset's versions.jsonl (`dataset.versions`) is written by `depgraph-upload`; G1 turns the records of the
in-scope documents into `Version` nodes with `HAS_VERSION` (Document -> every Version) and `SUPERSEDES` (newer ->
previous) edges. Sections and Passages belong to the current version only; older text lives in `history_path`.
Pure functions, unit-tested without a corpus.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from depgraph.core.errors import SetupError
from depgraph.shared.schemas import Edge, Node, Version, VersionRecord, edge_id, version_id

VERSION_SCHEMA = "version-v1"  # also the `method` of HAS_VERSION and SUPERSEDES


def load_version_records(path: Path | None) -> list[VersionRecord]:
    """The records of the dataset's versions.jsonl; [] when `path` is None or the file does not exist.

    A malformed line or a repeated (doc_id, order) stops with SetupError (exit code 2), naming the line."""
    if path is None or not path.exists():
        return []
    records: list[VersionRecord] = []
    seen: set[tuple[str, int]] = set()
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = VersionRecord.model_validate(json.loads(line))
            except (json.JSONDecodeError, ValidationError) as e:
                raise SetupError(
                    f"STOP: {path.name} line {i} is not a version record ({type(e).__name__}: {e})"
                ) from None
            if (r.doc_id, r.order) in seen:
                raise SetupError(f"STOP: {path.name} line {i} repeats version {r.order} of {r.doc_id}")
            seen.add((r.doc_id, r.order))
            records.append(r)
    return records


def build_versions(records: Sequence[VersionRecord], documents: Mapping[str, Node], run_id: str) -> list[Version]:
    """Version nodes of the documents in `documents` (the run's in-scope Document nodes, by doc_id), by node_id.

    A record without a title takes the Document's current one."""
    out = [
        Version(
            **{**r.model_dump(), "heading_path": r.heading_path or list(documents[r.doc_id].heading_path[:1])},
            node_id=version_id(r.doc_id, r.order),
            run_id=run_id,
        )
        for r in records
        if r.doc_id in documents
    ]
    return sorted(out, key=lambda v: v.node_id)


def version_edges(versions: Sequence[Version], run_id: str) -> list[Edge]:
    """HAS_VERSION from each Document to each of its versions; SUPERSEDES from version k to k-1 when both exist."""
    ids = {v.node_id for v in versions}
    edges: list[Edge] = []

    def edge(etype: str, source: str, target: str) -> Edge:
        return Edge(
            edge_id=edge_id(etype, source, target),
            edge_type=etype,  # type: ignore[arg-type]
            source=source,
            target=target,
            cross_document=False,
            method=VERSION_SCHEMA,
            run_id=run_id,
        )

    for v in versions:
        edges.append(edge("HAS_VERSION", v.doc_id, v.node_id))
        previous = version_id(v.doc_id, v.order - 1)
        if v.order > 1 and previous in ids:
            edges.append(edge("SUPERSEDES", v.node_id, previous))
    return sorted(edges, key=lambda e: e.edge_id)


def validate_versions(
    versions: Sequence[Version],
    edges: Sequence[Edge],
    documents: Mapping[str, Node],
    manifest_inputs: Mapping[str, str],
    id_prefix: str,
) -> dict[str, list[str]]:
    """What is wrong with the version layer (every list empty = fine).

    `documents`: the in-scope Document nodes by doc_id; `manifest_inputs`: sha256 by path under docs/ (the corpus
    manifest's `inputs`); a doc_id is `id_prefix` + that path."""
    by_doc: dict[str, list[Version]] = defaultdict(list)
    for v in versions:
        by_doc[v.doc_id].append(v)
    current = Counter(v.doc_id for v in versions if v.is_current)
    not_one_current = sorted(d for d in documents if current[d] != 1)
    hash_mismatch = sorted(
        v.node_id
        for v in versions
        if v.is_current and manifest_inputs.get(v.doc_id.removeprefix(id_prefix)) != v.content_hash
    )
    gaps = sorted(d for d, vs in by_doc.items() if sorted(v.order for v in vs) != list(range(1, len(vs) + 1)))
    not_latest_current = sorted(
        v.node_id for d, vs in by_doc.items() for v in vs if v.is_current and v.order != max(x.order for x in vs)
    )

    ids = {v.node_id for v in versions}
    node_of = {v.node_id: v for v in versions}
    bad_edges = sorted(
        e.edge_id
        for e in edges
        if e.edge_type not in ("HAS_VERSION", "SUPERSEDES")
        or e.target not in ids
        or (e.edge_type == "HAS_VERSION" and (e.source not in documents or node_of[e.target].doc_id != e.source))
        or (e.edge_type == "SUPERSEDES" and e.source not in ids)
    )
    has_version = Counter(e.target for e in edges if e.edge_type == "HAS_VERSION")
    not_one_owner = sorted(i for i in ids if has_version[i] != 1)
    supersedes = {(e.source, e.target) for e in edges if e.edge_type == "SUPERSEDES"}
    not_chain = sorted(
        d
        for d, vs in by_doc.items()
        if {(a, b) for a, b in supersedes if a in ids and node_of[a].doc_id == d}
        != {(version_id(d, v.order), version_id(d, v.order - 1)) for v in vs if v.order > 1}
    )
    return {
        "documents_without_one_current_version": not_one_current,
        "current_version_hash_not_in_manifest": hash_mismatch,
        "current_version_not_latest": not_latest_current,
        "version_orders_not_contiguous": gaps,
        "version_edges_invalid": bad_edges,
        "versions_without_one_document": not_one_owner,
        "supersedes_not_a_chain": not_chain,
    }


def version_stats(versions: Sequence[Version], edges: Sequence[Edge]) -> dict[str, Any]:
    per_doc = Counter(v.doc_id for v in versions)
    et = Counter(e.edge_type for e in edges)
    return {
        "schema": VERSION_SCHEMA,
        "versions": len(versions),
        "documents": len(per_doc),
        "documents_with_older_versions": sum(1 for n in per_doc.values() if n > 1),
        "max_versions_per_document": max(per_doc.values(), default=0),
        "upload_as": dict(sorted(Counter(v.upload_as for v in versions).items())),
        "edges": {"HAS_VERSION": et["HAS_VERSION"], "SUPERSEDES": et["SUPERSEDES"]},
    }

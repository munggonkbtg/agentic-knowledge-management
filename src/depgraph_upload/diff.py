"""What an upload changed in the run's graph files, and the DEPENDS edges it makes stale (docs/upload_plan.md 4.6
step 7, decision 79).

After G0-G2 the sections of `nodes.jsonl` are compared with the snapshot taken before the job. Every DEPENDS edge
with an endpoint among the added, changed or removed sections is dropped from the DEPENDS files (they were judged
on other text, or point at nothing); the added and changed sections wait for the DEPENDS round.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from depgraph.core.layout import RunLayout
from depgraph.shared.files import iter_jsonl, write_jsonl
from depgraph.shared.schemas import Edge


class NodeDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents_added: list[str] = Field(default_factory=list)
    documents_changed: list[str] = Field(default_factory=list)
    documents_removed: list[str] = Field(default_factory=list)
    sections_added: list[str] = Field(default_factory=list)
    sections_changed: list[str] = Field(default_factory=list)
    sections_removed: list[str] = Field(default_factory=list)

    @property
    def touched_sections(self) -> set[str]:
        return {*self.sections_added, *self.sections_changed, *self.sections_removed}


def _hashes(path: Path) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {"Document": {}, "Section": {}}
    if path.exists():
        for n in iter_jsonl(path):
            if n["node_type"] in out:
                out[n["node_type"]][n["node_id"]] = n["content_hash"]
    return out


def node_diff(old_nodes: Path, new_nodes: Path) -> NodeDiff:
    """Compare two nodes.jsonl files (a missing file has no nodes)."""
    old, new = _hashes(old_nodes), _hashes(new_nodes)

    def parts(kind: str) -> tuple[list[str], list[str], list[str]]:
        o, n = old[kind], new[kind]
        return (
            sorted(set(n) - set(o)),
            sorted(k for k in set(o) & set(n) if o[k] != n[k]),
            sorted(set(o) - set(n)),
        )

    da, dc, dr = parts("Document")
    sa, sc, sr = parts("Section")
    return NodeDiff(
        documents_added=da,
        documents_changed=dc,
        documents_removed=dr,
        sections_added=sa,
        sections_changed=sc,
        sections_removed=sr,
    )


def depends_files(lay: RunLayout) -> list[Path]:
    return [lay.edges_depends_within, lay.edges_depends_cross]


def prune_depends(lay: RunLayout, touched: set[str]) -> dict[str, int]:
    """Drop DEPENDS edges with an endpoint in `touched` from each DEPENDS file that exists. Returns {file: dropped}.

    A run without DEPENDS files is left as it is (nothing written)."""
    dropped: dict[str, int] = {}
    for path in depends_files(lay):
        if not path.exists():
            continue
        rows = list(iter_jsonl(path))
        keep = [r for r in rows if r["source"] not in touched and r["target"] not in touched]
        if len(keep) != len(rows):
            write_jsonl(path, keep, Edge, "edge_id")
        dropped[lay.rel(path)] = len(rows) - len(keep)
    return dropped


def edge_counts(lay: RunLayout, files: list[Path]) -> dict[str, int]:
    """Edges by type over the given run files (missing files count as empty)."""
    c: Counter[str] = Counter()
    for path in files:
        if path.exists():
            c.update(e["edge_type"] for e in iter_jsonl(path))
    return dict(sorted(c.items()))


def graph_files(lay: RunLayout) -> list[Path]:
    """Every edge file G5 may load."""
    return [
        lay.edges_structural,
        lay.edges_passage,
        lay.edges_version,
        lay.edges_related,
        lay.edges_depends_within,
        lay.edges_depends_cross,
    ]


def node_counts(lay: RunLayout) -> dict[str, int]:
    c: Counter[str] = Counter()
    for path in (lay.nodes, lay.passages, lay.versions):
        if path.exists():
            c.update(n["node_type"] for n in iter_jsonl(path))
    return dict(sorted(c.items()))


def summary(before: RunLayout, after: RunLayout, diff: NodeDiff, dropped: dict[str, int]) -> dict[str, Any]:
    return {
        "nodes": {"before": node_counts(before), "after": node_counts(after)},
        "edges": {
            "before": edge_counts(before, graph_files(before)),
            "after": edge_counts(after, graph_files(after)),
        },
        "changes": diff.model_dump(),
        "depends_dropped": dropped,
    }

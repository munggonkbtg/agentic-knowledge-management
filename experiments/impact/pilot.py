"""Pilot evaluation: upload one event's document into a scratch copy of the knowledge base and list the sections
of other pages it affects.

The pilot is a folder with `pilot_pages*.txt` (the pages whose sections may be returned) and `pilot_events.jsonl`.
The knowledge base at its base state is the config's run (`output/<run_id>/`, G0-G2 done) and the dataset's docs/;
neither is ever written: an upload works on a copy under `work`, and deleting `work` is the reset.

Affected units are section ids (the prefix of the block ids in `must_flag_units`). They are found by walking the
edge files from the sections the upload diff marks as added or changed, in the direction of the viewer's dependents
query (`impact.graph.impact_adjacency`): REFERENCES and DEPENDS backwards, RELATED both ways. No Neo4j.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

from depgraph.core.config import Config
from depgraph.core.files import read_jsonl
from depgraph.core.layout import RunLayout
from depgraph.graph.related import Rule
from depgraph.upload.diff import NodeDiff, node_diff
from impact.graph import KINDS, impact_adjacency, load_edges, propagate, read_depends

KB_PREFIX = "kubernetes/docs/"  # prefix of document_path_in_kb and must_flag_documents
ID_PREFIX = "content/en/docs/"  # dataset.yaml id_prefix


def doc_id_of(path_in_kb: str) -> str:
    if not path_in_kb.startswith(KB_PREFIX):
        raise ValueError(f"{path_in_kb!r} does not start with {KB_PREFIX!r}")
    return ID_PREFIX + path_in_kb[len(KB_PREFIX) :]


def load_pilot(pilot: Path, incoming: Path, split: str | None) -> tuple[frozenset[str], list[dict[str, Any]]]:
    """(pilot pages as doc ids, events of `split` by event_id). Each event is its pilot_events.jsonl row plus
    `expected` (expected.json) and `document` (path of document.md)."""
    files = sorted(pilot.glob("pilot_pages*.txt"))
    if len(files) != 1:
        raise FileNotFoundError(f"expected one pilot_pages*.txt in {pilot}, found {len(files)}")
    lines = files[0].read_text(encoding="utf-8").splitlines()
    pages = frozenset(x.strip() for x in lines if x.strip() and not x.startswith("#"))
    events = []
    for row in read_jsonl(pilot / "pilot_events.jsonl"):
        if split is not None and row["split"] != split:
            continue
        folder = incoming / row["folder"]
        expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        events.append({**row, "expected": expected, "document": folder / "document.md"})
    return pages, sorted(events, key=lambda e: e["event_id"])


def scratch_config(cfg: Config, work: Path) -> Config:
    """`cfg` with the dataset, output and runs folders under `work`; the embedding cache stays the config's."""
    return cfg.model_copy(
        update={
            "dataset": cfg.dataset.model_copy(update={"root": work / "dataset"}),
            "paths": cfg.paths.model_copy(update={"output": work / "output", "runs": work / "runs"}),
        }
    )


def scratch_upload(cfg: Config, event: dict[str, Any] | None, work: Path) -> tuple[NodeDiff, Config, dict[str, Any]]:
    """Copy docs/ and the base run into `work`, put the event's document.md at its `document_path_in_kb` and run
    G0, G1 and G2 there. Returns (diff against the base nodes.jsonl, the scratch config, G2's embedding info).
    `event` None uploads nothing (a check: the diff must be empty). G2 encodes only sections the cache lacks, with
    the local embedding model."""
    from depgraph.pipeline.g0_corpus import run_g0
    from depgraph.pipeline.g1_structural import run_g1
    from depgraph.pipeline.g2_related import run_g2

    if work.exists():
        shutil.rmtree(work)
    scratch = scratch_config(cfg, work)
    root = scratch.dataset.root
    shutil.copytree(cfg.dataset.root / "docs", root / "docs")
    for name in ("dataset.yaml", "_site"):
        if (cfg.dataset.root / name).exists():
            (root / name).symlink_to(cfg.dataset.root / name)
    shutil.copytree(cfg.out_dir, scratch.out_dir)
    if event is not None:
        dest = root / "docs" / event["document_path_in_kb"][len(KB_PREFIX) :]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(event["document"], dest)
    run_g0(scratch, check_env=False)
    run_g1(scratch)
    g2 = run_g2(scratch)
    embedding = g2.get("embedding") or {}
    info = {k: embedding[k] for k in ("texts", "cached", "embedded", "skipped") if k in embedding}
    return node_diff(cfg.layout.nodes, scratch.layout.nodes), scratch, info


def _doc(node_id: str) -> str:
    return node_id.split("#", 1)[0]


def affected_units(
    seeds: Collection[str],
    layout: RunLayout,
    related_rule: Rule,
    kinds: Sequence[str] = KINDS,
    depth: int = 2,
    decay: float = 0.5,
    depends_files: Sequence[Path] = (),
    pages: Collection[str] | None = None,
    dest_doc: str | None = None,
    pilot_graph: Path | None = None,
    tie: dict[str, float] | None = None,
) -> tuple[list[tuple[str, float]], dict[str, Any]]:
    """Sections reached from `seeds` (the upload's added and changed sections) within `depth` edges of `kinds`,
    best first: a section `h` edges away scores `decay**h`. Sections with the same score are ordered by `tie`
    (higher first, e.g. BM25 on the changed lines), then by id. Sections of `dest_doc` and of pages outside `pages`
    are not returned. Also returns what was read.

    REFERENCES and RELATED come from `layout` (the scratch run after the upload). With `pilot_graph` (a folder with
    edges_structural.jsonl and edges_related.jsonl filtered to the pilot pages) they come from there instead, plus
    the scratch run's edges that touch `dest_doc` and stay on `pages`: the pilot graph knows nothing of the upload,
    and its own edges of the page being replaced are out of date. Without it, paths may pass through any page.
    DEPENDS comes only from `depends_files` (G3 / G4 edges or judgements); without them DEPENDS has no edges."""
    bad = set(kinds) - set(KINDS)
    if bad:
        raise ValueError(f"unknown edge types {sorted(bad)}; choose from {KINDS}")
    by_kind, _ = load_edges(layout, related_rule)
    if pilot_graph is not None:
        base, _ = load_edges(RunLayout(pilot_graph), related_rule)
        allowed = {*(pages or ()), dest_doc}
        for k in ("REFERENCES", "RELATED"):
            fresh = [
                e
                for e in by_kind[k]
                if dest_doc in (_doc(e["source"]), _doc(e["target"]))
                and {_doc(e["source"]), _doc(e["target"])} <= allowed
            ]
            by_kind[k] = [e for e in base[k] if dest_doc not in (_doc(e["source"]), _doc(e["target"]))] + fresh
    by_kind["DEPENDS"], read = [], []  # the run's own DEPENDS files are not the pilot's: only the files given count
    for path in depends_files:
        edges, info = read_depends(path)
        by_kind["DEPENDS"] += edges
        read.append(info)
    adj = impact_adjacency((e for k in kinds for e in by_kind[k]), kinds)
    doc_of = {n["node_id"]: n["doc_id"] for n in read_jsonl(layout.nodes) if n["node_type"] == "Section"}
    seed_set = set(seeds)
    candidates = [s for s, d in doc_of.items() if d != dest_doc and (pages is None or d in pages) and s not in seed_set]
    scores = propagate({}, candidates, adj, 0, depth, decay, dict.fromkeys(sorted(seed_set), 1.0))
    allowed_ids, tie = set(candidates), tie or {}
    ranked = sorted((s for s in scores if s in allowed_ids), key=lambda s: (-scores[s], -tie.get(s, 0.0), s))
    used = {"edges": {k: len(by_kind[k]) for k in kinds}, "depends_files": read}
    return [(s, round(scores[s], 6)) for s in ranked], used

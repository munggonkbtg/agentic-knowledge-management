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
from impact.graph import KINDS, impact_adjacency, load_edges, propagate
from impact.harness import rank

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


def affected_units(
    seeds: Collection[str],
    layout: RunLayout,
    related_rule: Rule,
    kinds: Sequence[str] = KINDS,
    depth: int = 2,
    decay: float = 0.5,
    depends_file: Path | None = None,
    pages: Collection[str] | None = None,
    dest_doc: str | None = None,
) -> tuple[list[tuple[str, float]], dict[str, Any]]:
    """Sections reached from `seeds` (the upload's added and changed sections) within `depth` edges of `kinds`,
    best first: a section `h` edges away scores `decay**h`, ties by id. Sections of `dest_doc` and of pages outside
    `pages` are not returned (paths may still pass through them). DEPENDS comes only from `depends_file` (G3 / G4
    edges or judgements); without it DEPENDS has no edges. Also returns what was read."""
    bad = set(kinds) - set(KINDS)
    if bad:
        raise ValueError(f"unknown edge types {sorted(bad)}; choose from {KINDS}")
    by_kind, info = load_edges(layout, related_rule, depends_file)
    if depends_file is None:
        by_kind["DEPENDS"] = []  # the run's own DEPENDS files are not the pilot's: only the file given counts
    adj = impact_adjacency((e for k in kinds for e in by_kind[k]), kinds)
    doc_of = {n["node_id"]: n["doc_id"] for n in read_jsonl(layout.nodes) if n["node_type"] == "Section"}
    seed_set = set(seeds)
    candidates = sorted(
        s for s, d in doc_of.items() if d != dest_doc and (pages is None or d in pages) and s not in seed_set
    )
    scores = propagate({}, candidates, adj, 0, depth, decay, dict.fromkeys(sorted(seed_set), 1.0))
    used = {"edges": {k: len(by_kind[k]) for k in kinds}, "depends_file": info.get("depends_file")}
    return [(s, round(scores[s], 6)) for s in rank(scores, candidates)], used

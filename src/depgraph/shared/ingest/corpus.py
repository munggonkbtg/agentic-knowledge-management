"""Read this run's corpus (the ingest output in output/<run_id>/corpus/) and the optional holdout file.

The corpus is built from `dataset.root` by g0 (or `depgraph ingest`); stages after it never read the dataset
folder. `load_corpus` stops if the corpus is missing or was built from another dataset folder.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from depgraph.core.config import Config
from depgraph.core.errors import SetupError
from depgraph.shared.files import iter_jsonl, sha256_file
from depgraph.shared.ingest import CORPUS_FILES
from depgraph.shared.ingest.dataset import matches


class CorpusMissing(SetupError):
    """No usable corpus for this run (exit code 2)."""


@dataclass
class Corpus:
    units: dict[str, dict[str, Any]]  # every unit in the corpus, by unit_id
    edges: list[dict[str, Any]]  # every corpus edge (CONTAINS, REFERENCES)
    masks: list[dict[str, Any]]  # holdout links (empty without dataset.holdout)
    scope_docs: list[str]  # doc_ids this run uses, sorted
    id_prefix: str = ""
    scope_doc_set: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.scope_doc_set = set(self.scope_docs)


def read_manifest(cfg: Config) -> dict[str, Any]:
    path = cfg.corpus_dir / "manifest.json"
    if not path.exists() or not all((cfg.corpus_dir / f).exists() for f in CORPUS_FILES):
        raise CorpusMissing(f"STOP: no corpus in {cfg.corpus_dir}; run g0 first")
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    built_from = Path(manifest["dataset"]["root"]).resolve()
    if built_from != cfg.dataset.root.resolve():
        raise CorpusMissing(
            f"STOP: the corpus in {cfg.corpus_dir} was built from {built_from}, "
            f"but dataset.root is {cfg.dataset.root}; run g0 again"
        )
    return manifest


def select_docs(units: dict[str, dict[str, Any]], id_prefix: str, include: list[str], limit: int | None) -> list[str]:
    """Document ids whose path relative to docs/ matches an include glob, sorted, the first `limit` of them."""
    docs = sorted(
        u["doc_id"]
        for u in units.values()
        if u["unit_type"] == "document" and matches(u["doc_id"].removeprefix(id_prefix), include) is not None
    )
    return docs[:limit] if limit is not None else docs


def load_holdout(cfg: Config) -> list[dict[str, Any]]:
    path = cfg.dataset.holdout
    if path is None:
        return []
    if not path.exists():
        raise CorpusMissing(f"STOP: dataset.holdout {path} does not exist")
    return list(iter_jsonl(path))


def load_corpus(cfg: Config) -> Corpus:
    manifest = read_manifest(cfg)
    prefix = manifest["dataset"]["spec"]["id_prefix"]
    d = cfg.corpus_dir
    units = {u["unit_id"]: u for u in iter_jsonl(d / "units.jsonl")}
    edges = list(iter_jsonl(d / "edges.jsonl"))
    docs = select_docs(units, prefix, cfg.scope.include, cfg.scope.limit_docs)
    return Corpus(units=units, edges=edges, masks=load_holdout(cfg), scope_docs=docs, id_prefix=prefix)


def corpus_inputs(cfg: Config) -> dict[str, Any]:
    """What G1's outputs depend on: the corpus files, the holdout file and the versions file (for the resume
    fingerprint)."""
    manifest = read_manifest(cfg)
    holdout, versions = cfg.dataset.holdout, cfg.dataset.versions
    return {
        "corpus": manifest["outputs"],
        "holdout": sha256_file(holdout) if holdout is not None and holdout.exists() else None,
        "versions": sha256_file(versions) if versions is not None and versions.exists() else None,
    }

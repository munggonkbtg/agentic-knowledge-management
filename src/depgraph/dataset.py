"""Read-only access to kms-dataset (data/processed/k8s). Nothing here writes into the dataset."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config
from .jsonl import iter_jsonl, sha256_file

K8S_FILES = ("documents.jsonl", "units.jsonl", "edges.jsonl", "link_masks.jsonl")


@dataclass
class Corpus:
    units: dict[str, dict[str, Any]]            # every unit in the corpus, by unit_id
    edges: list[dict[str, Any]]                 # every dataset edge
    masks: list[dict[str, Any]]                 # link_masks.jsonl
    scope_docs: list[str]                       # doc_ids in scope, sorted
    scope_doc_set: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.scope_doc_set = set(self.scope_docs)


def select_docs(units: dict[str, dict[str, Any]], doc_prefix: str, limit: int | None) -> list[str]:
    docs = sorted(u["doc_id"] for u in units.values()
                  if u["unit_type"] == "document" and u["doc_id"].startswith(doc_prefix))
    return docs[:limit] if limit is not None else docs


def load_corpus(cfg: Config) -> Corpus:
    d = cfg.k8s_dir
    units = {u["unit_id"]: u for u in iter_jsonl(d / "units.jsonl")}
    edges = list(iter_jsonl(d / "edges.jsonl"))
    masks = list(iter_jsonl(d / "link_masks.jsonl"))
    docs = select_docs(units, cfg.scope.doc_prefix, cfg.scope.limit_docs)
    return Corpus(units=units, edges=edges, masks=masks, scope_docs=docs)


def manifest_check(cfg: Config, files: tuple[str, ...] = K8S_FILES) -> dict[str, Any]:
    """Compare sha256 of the dataset files this pilot reads against data/processed/MANIFEST.json."""
    manifest = json.loads((cfg.dataset_processed / "MANIFEST.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for name in files:
        key = f"k8s/{name}"
        path: Path = cfg.k8s_dir / name
        expected = manifest["files"].get(key, {}).get("sha256")
        actual = sha256_file(path) if path.exists() else None
        out[key] = {"expected": expected, "actual": actual,
                    "match": expected is not None and expected == actual}
    return out

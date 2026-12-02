"""parity-check: compare an ingest output with a reference corpus (kms-dataset v0.2 `data/processed/k8s`).

Used as the migration gate: the new ingest must give the same documents, units and edges (ids, text, every
field). Files are compared byte for byte first; on a difference, records are matched by id to say what differs.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from depgraph.infra.jsonl import iter_jsonl, sha256_file

KEYS = {"documents.jsonl": "doc_id", "units.jsonl": "unit_id", "edges.jsonl": "edge_id"}
EXAMPLES = 5


def compare_file(new: Path, ref: Path, key: str) -> dict[str, Any]:
    if not new.exists() or not ref.exists():
        return {"identical": False, "missing_file": str(new if not new.exists() else ref)}
    if sha256_file(new) == sha256_file(ref):
        return {"identical": True, "records": sum(1 for _ in iter_jsonl(new))}
    a = {r[key]: r for r in iter_jsonl(new)}
    b = {r[key]: r for r in iter_jsonl(ref)}
    only_new = sorted(set(a) - set(b))
    only_ref = sorted(set(b) - set(a))
    fields: Counter[str] = Counter()
    examples: list[dict[str, Any]] = []
    for k in sorted(set(a) & set(b)):
        if a[k] == b[k]:
            continue
        diff = sorted(f for f in set(a[k]) | set(b[k]) if a[k].get(f) != b[k].get(f))
        fields.update(diff)
        if len(examples) < EXAMPLES:
            examples.append({key: k, "fields": {f: {"new": a[k].get(f), "ref": b[k].get(f)} for f in diff}})
    order_only = not only_new and not only_ref and not fields
    return {
        "identical": False,
        "same_records_different_order_or_format": order_only,
        "records": {"new": len(a), "ref": len(b)},
        "only_in_new": {"n": len(only_new), "examples": only_new[:EXAMPLES]},
        "only_in_ref": {"n": len(only_ref), "examples": only_ref[:EXAMPLES]},
        "different_fields": dict(fields.most_common()),
        "examples": examples,
    }


def parity_check(corpus_dir: Path, reference_dir: Path) -> dict[str, Any]:
    files = {name: compare_file(corpus_dir / name, reference_dir / name, key) for name, key in KEYS.items()}
    return {"identical": all(v["identical"] for v in files.values()), "files": files}

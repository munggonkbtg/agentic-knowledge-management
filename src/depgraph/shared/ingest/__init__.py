"""Ingest: a dataset folder of raw markdown -> corpus files (documents, units, edges) that G1 builds on.

Input: `<dataset>/docs/**` (+ optional `dataset.yaml`, `<site_dir>/` files), read-only.
Output (`out_dir`, normally output/<run_id>/corpus/):
- documents.jsonl, units.jsonl, edges.jsonl: same records, ids and order as kms-dataset v0.2 Phase 3/4, without
  `n_tokens` (counted by G1 with the embedding tokenizer, decision 86);
- unresolved_links.jsonl, excluded.jsonl: what did not become an edge / a document, and why;
- manifest.json: sha256 of every input file and of dataset.yaml, the spec, the ingest version;
- stats.json: counts.
Masked (held-out) links are not applied here: they belong to an evaluation, not to the data (see G1).
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from depgraph.core.errors import SetupError
from depgraph.shared.files import now_utc, sha256_file, sha256_text, write_json, write_jsonl_ordered
from depgraph.shared.ingest.dataset import Source, open_source, scope_reason
from depgraph.shared.ingest.dialects import SiteData, build_dialect, site_files_needed
from depgraph.shared.ingest.markdown import build_edges, parse_document, split_front_matter

INGEST_VERSION = "ingest-v6"  # bump when parsing or link rules change; part of manifest.json (v2: no n_tokens;
# v3: slug keeps combining marks, decision 105; v4: shared link rules for every dialect, decision 118;
# v5: no block begins inside a Hugo comment or tag, decision 119; v6: lines split as markdown-it does, decision 126)
SHORTCODE_HINT = ("{{<", "{{%")  # a commonmark dataset with these in DIALECT_HINT_SHARE of its pages is likely Hugo
DIALECT_HINT_SHARE = 0.2
CORPUS_FILES = ("documents.jsonl", "units.jsonl", "edges.jsonl")


def build_corpus(
    src: Source,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """(documents, units, edges, details) for a dataset. Pure apart from reading `src`."""
    spec = src.spec
    md = [f for f in src.files if f.endswith(".md")]
    texts = {src.doc_id(f): src.read(f) for f in md}
    fms = {d: split_front_matter(t)[0] for d, t in texts.items()}
    excluded: dict[str, str] = {}
    included: list[str] = []
    for f in src.files:
        d = src.doc_id(f)
        reason = scope_reason(f, fms[d], spec.scope) if d in texts else "not_markdown"
        if reason:
            excluded[d] = reason
        else:
            included.append(d)

    site = SiteData(
        spec=spec,
        front_matter=fms,
        site_files={p: t for p in site_files_needed(spec) if (t := src.site_file(p)) is not None},
    )
    dialect = build_dialect(site)
    render_stats: Counter[str] = Counter()
    docs: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []
    for d in sorted(included):
        doc, us = parse_document(d, texts[d], spec.source.sha, dialect, render_stats)
        docs.append(doc)
        units.extend(us)
    edges, unresolved, link_stats = build_edges({d: texts[d] for d in included}, units, dialect)
    details = {
        "excluded": excluded,
        "unresolved": unresolved,
        "link_stats": dict(sorted(link_stats.items())),
        "render_stats": dict(sorted(render_stats.items())),
        "dialect_hint": dialect_hint(spec.dialect, [texts[d] for d in included]),
        "site_files": {p: sha256_text(t) for p, t in sorted(site.site_files.items())},
    }
    return docs, units, edges, details


def dialect_hint(dialect: str, texts: list[str]) -> str | None:
    """A hint when the pages look written for Hugo but the dataset reads them as plain CommonMark. Only reported
    (G0 stats): switching dialect renders headings differently and so renames sections (decision 118)."""
    hugo = sum(any(m in t for m in SHORTCODE_HINT) for t in texts)
    if dialect == "commonmark" and texts and hugo >= DIALECT_HINT_SHARE * len(texts):
        return f"{hugo} of {len(texts)} pages use Hugo shortcodes; add `dialect: hugo` to dataset.yaml to render them"
    return None


class IngestError(SetupError):
    """A setup problem with the dataset folder (exit code 2). Nothing is written."""


def _open(dataset_root: Path) -> Source:
    import yaml
    from pydantic import ValidationError

    where = f"STOP: dataset {dataset_root}"
    try:
        return open_source(dataset_root)
    except FileNotFoundError as e:
        raise IngestError(f"{where}: {e}") from None
    except OSError as e:  # permission denied, file locked by another program, ...
        raise IngestError(f"{where}: {_cannot_read(e)}") from None
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, x['loc'])) or '(top level)'}: {x['msg']}" for x in e.errors())
        raise IngestError(f"{where}: dataset.yaml is invalid ({problems})") from None
    except (yaml.YAMLError, ValueError) as e:
        raise IngestError(f"{where}: dataset.yaml cannot be read ({e})") from None


def _cannot_read(e: OSError) -> str:
    return f"cannot read {e.filename or 'a file'} ({e.strerror or type(e).__name__})"


def run_ingest(dataset_root: Path, out_dir: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    src = _open(dataset_root)
    if not any(f.endswith(".md") for f in src.files):
        raise IngestError(
            f"STOP: dataset {src.root}: no .md files under {src.docs} ({len(src.files)} other files); "
            "add markdown files there"
        )
    try:
        docs, units, edges, det = build_corpus(src)
    except OSError as e:  # a file listed by _open that cannot be read now
        raise IngestError(f"STOP: dataset {src.root}: {_cannot_read(e)}") from None
    if not docs:
        reasons = Counter(r.split(":", 1)[0] for r in det["excluded"].values())
        raise IngestError(
            f"STOP: dataset {src.root}: no documents in scope ({len(src.files)} files under "
            f"{src.spec.docs_dir}/; excluded: {dict(reasons) or 'none'}). Check the folder and scope.include."
        )

    # the files below are replaced one by one: until the new manifest is written, no stage may read a half-new corpus
    (out_dir / "manifest.json").unlink(missing_ok=True)
    files = {
        "documents.jsonl": write_jsonl_ordered(out_dir / "documents.jsonl", docs),
        "units.jsonl": write_jsonl_ordered(out_dir / "units.jsonl", units),
        "edges.jsonl": write_jsonl_ordered(out_dir / "edges.jsonl", edges),
        "unresolved_links.jsonl": write_jsonl_ordered(out_dir / "unresolved_links.jsonl", det["unresolved"]),
        "excluded.jsonl": write_jsonl_ordered(
            out_dir / "excluded.jsonl", ({"doc_id": k, "reason": v} for k, v in sorted(det["excluded"].items()))
        ),
    }
    manifest = {
        "ingest_version": INGEST_VERSION,
        "dataset": {"root": str(src.root), "spec_sha256": src.spec_sha256, "spec": src.spec.model_dump(mode="json")},
        "inputs": src.file_sha256,
        "site_files": det["site_files"],
        "outputs": {n: sha256_file(out_dir / n) for n in CORPUS_FILES},
    }
    manifest["fingerprint"] = hashlib.sha256(
        json.dumps(
            {"v": INGEST_VERSION, "spec": src.spec_sha256, "inputs": src.file_sha256, "site": det["site_files"]},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    write_json(out_dir / "manifest.json", manifest)

    ut = Counter(u["unit_type"] for u in units)
    et = Counter(e["edge_type"] for e in edges)
    stats = {
        "stage": "ingest",
        "created_at": now_utc(),
        "dataset": src.spec.name,
        "dialect": src.spec.dialect,
        "fingerprint": manifest["fingerprint"],
        "files": files,
        "inputs": {"files": len(src.files), "excluded": Counter(r.split(":", 1)[0] for r in det["excluded"].values())},
        "units": dict(sorted(ut.items())),
        "edges": dict(sorted(et.items())),
        "references_cross_document": sum(1 for e in edges if e["edge_type"] == "REFERENCES" and e["cross_document"]),
        "links": det["link_stats"],
        "render": det["render_stats"],
        "dialect_hint": det["dialect_hint"],
        "seconds": round(time.perf_counter() - t0, 1),
    }
    write_json(out_dir / "stats.json", stats)
    return stats

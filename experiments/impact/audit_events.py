"""Audit of the incoming-document events before any impact-finding method is run on them (no model, no LLM).

Reads a corpus (`units.jsonl`, written by `depgraph g0` or `depgraph ingest`) and the dataset's
`eval/incoming_documents/` folder, and reports for one split:

- how many events can be scored (non-empty `must_flag_units`), by upload type and expected classification;
- the labels lifted from blocks to sections (the graph's node level), and how many labels the corpus lacks;
- where the labels are: in the page the document is uploaded to, or in other pages; inside `--scope` or not;
- how literal the task is: the share of labelled units / sections whose text holds the event's `fact.old_value`,
  and what a search for that string alone would score against the labels. `old_value` is part of the answer key,
  so this is a diagnostic of the data, not a method.

    uv run python experiments/impact/audit_events.py --corpus output/<run_id>/corpus \
        --incoming ../kms-dataset/kubernetes/eval/incoming_documents --split dev
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from depgraph.core.files import read_jsonl, sha256_file

STRUCTURAL = ("document", "section")
_WS = re.compile(r"\s+")


def norm(text: str) -> str:
    """Lowercase, whitespace collapsed: the form in which `old_value` is looked for."""
    return _WS.sub(" ", text).strip().lower()


def section_of(units: dict[str, dict[str, Any]], unit_id: str) -> str | None:
    """The section holding a unit (itself when it is a section); None when it is not in the corpus or sits
    directly under the document."""
    u = units.get(unit_id)
    while u is not None and u["unit_type"] not in STRUCTURAL:
        u = units.get(u.get("parent_id") or "")
    return u["unit_id"] if u is not None and u["unit_type"] == "section" else None


@dataclass(frozen=True)
class Event:
    event_id: str
    source: str
    upload_as: str
    classification: str | None
    label_quality: str | None
    dest_doc_id: str  # corpus doc_id of `document_path_in_kb`
    must_flag_units: tuple[str, ...]
    not_to_change: tuple[str, ...]
    old_value: str | None
    document: Path
    cluster: str | None = None  # events that are not independent share it (within-document cases of one fact, one page)
    fact: str | None = None  # `fact` of expected.json as one line (statement, old -> new), for reports only


def label_files(incoming: Path, split: str) -> list[Path]:
    """The files the labels of `split` are read from: index.jsonl and each event's expected.json."""
    out = [incoming / "index.jsonl"]
    for row in read_jsonl(incoming / "index.jsonl"):
        if row["split"] == split:
            out.append(incoming / Path(*row["folder"].split("/")[1:]) / "expected.json")
    return out


def files_sha256(files: Iterable[Path], root: Path) -> str:
    """One sha256 over several files: their paths relative to `root` and their sha256, in path order."""
    lines = sorted(f"{p.relative_to(root).as_posix()} {sha256_file(p)}" for p in files)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def load_events(incoming: Path, split: str, kb_prefix: str, id_prefix: str) -> list[Event]:
    """Events of `split`, by event_id. `document_path_in_kb` (`<kb_prefix><path>`) becomes `<id_prefix><path>`."""
    out = []
    for row in read_jsonl(incoming / "index.jsonl"):
        if row["split"] != split:
            continue
        folder = incoming / Path(*row["folder"].split("/")[1:])  # "incoming_documents/<...>" -> <incoming>/<...>
        exp = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        path = exp["document_path_in_kb"]
        if not path.startswith(kb_prefix):
            raise ValueError(f"{row['event_id']}: document_path_in_kb {path!r} does not start with {kb_prefix!r}")
        fact = exp.get("fact") or {}
        old = fact.get("old_value")
        out.append(
            Event(
                event_id=row["event_id"],
                source=row["source"],
                upload_as=row["upload_as"],
                classification=row.get("expected_classification"),
                label_quality=exp.get("label_quality"),
                dest_doc_id=id_prefix + path[len(kb_prefix) :],
                must_flag_units=tuple(exp.get("must_flag_units") or ()),
                not_to_change=tuple(exp.get("related_units_not_to_change") or ()),
                old_value=old if isinstance(old, str) and old.strip() else None,
                document=folder / "document.md",
                fact=fact_line(fact),
            )
        )
    return sorted(out, key=lambda e: e.event_id)


def fact_line(fact: dict[str, Any]) -> str | None:
    """`statement [old -> new]`, the parts present; None when the event has no fact."""
    statement = str(fact.get("statement") or "").strip()
    old, new = fact.get("old_value"), fact.get("new_value")
    change = f"[{old} -> {new}]" if old or new else ""
    return " ".join(x for x in (statement, change) if x) or None


def prf(found: set[str], gold: set[str]) -> dict[str, float | int | None]:
    tp = len(found & gold)
    return {
        "found": len(found),
        "gold": len(gold),
        "tp": tp,
        "precision": round(tp / len(found), 4) if found else None,
        "recall": round(tp / len(gold), 4) if gold else None,
    }


def audit_event(e: Event, units: dict[str, dict[str, Any]], sections_text: dict[str, str]) -> dict[str, Any]:
    """One row per event: its labels at section level and how literal they are."""
    lifted = {u: section_of(units, u) for u in e.must_flag_units}
    gold = {s for s in lifted.values() if s is not None}
    row: dict[str, Any] = {
        "event_id": e.event_id,
        "source": e.source,
        "upload_as": e.upload_as,
        "classification": e.classification,
        "label_quality": e.label_quality,
        "dest_doc_id": e.dest_doc_id,
        "dest_in_kb": e.dest_doc_id in units,
        "must_flag_units": len(e.must_flag_units),
        "units_not_in_corpus": sorted(u for u, s in lifted.items() if s is None),
        "must_flag_sections": sorted(gold),
        "must_flag_docs": sorted({units[s]["doc_id"] for s in gold}),
        "sections_in_dest_doc": sum(units[s]["doc_id"] == e.dest_doc_id for s in gold),
        "not_to_change_units": len(e.not_to_change),
        "unit_types": dict(Counter(units[u]["unit_type"] for u in e.must_flag_units if u in units)),
    }
    if e.old_value is not None:
        needle = norm(e.old_value)
        in_units = [u for u in e.must_flag_units if u in units and needle in norm(units[u]["text"])]
        # the page the document replaces is not a candidate: a system would not flag the page being uploaded
        hits = {s for s, t in sections_text.items() if needle in t and units[s]["doc_id"] != e.dest_doc_id}
        scored_gold = {s for s in gold if units[s]["doc_id"] != e.dest_doc_id}
        doc_text = norm(e.document.read_text(encoding="utf-8")) if e.document.exists() else ""
        row["old_value"] = {
            "chars": len(e.old_value),
            "in_document_md": needle in doc_text,
            "units_holding_it": len(in_units),
            "sections_holding_it": sum(needle in sections_text[s] for s in gold),
            "kb_sections_holding_it": len(hits),
            "string_search": prf(hits, scored_gold),
        }
    return row


def _dist(xs: list[int]) -> dict[str, Any]:
    if not xs:
        return {}
    s = sorted(xs)
    return {"n": len(s), "min": s[0], "median": statistics.median(s), "max": s[-1], "sum": sum(s)}


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _mean(xs: Iterable[float | int | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def summarise(rows: list[dict[str, Any]], units: dict[str, dict[str, Any]], scope: str | None) -> dict[str, Any]:
    scorable = [r for r in rows if r["must_flag_sections"]]
    with_old = [r for r in scorable if "old_value" in r]
    n_units = sum(r["must_flag_units"] - len(r["units_not_in_corpus"]) for r in with_old)
    n_secs = sum(len(r["must_flag_sections"]) for r in with_old)
    out: dict[str, Any] = {
        "events": len(rows),
        "events_by_type": dict(
            sorted(Counter(f"{r['source']}|{r['upload_as']}|{r['classification']}" for r in rows).items())
        ),
        "scorable_events": len(scorable),
        "scorable_by_type": dict(
            sorted(Counter(f"{r['source']}|{r['upload_as']}|{r['classification']}" for r in scorable).items())
        ),
        "events_without_labels": len(rows) - len(scorable),
        "label_quality": dict(Counter(r["label_quality"] or "none" for r in rows)),
        "dest_already_in_kb": sum(r["dest_in_kb"] for r in rows),
        "units_not_in_corpus": sum(len(r["units_not_in_corpus"]) for r in rows),
        "must_flag_units_per_event": _dist([r["must_flag_units"] for r in scorable]),
        "must_flag_sections_per_event": _dist([len(r["must_flag_sections"]) for r in scorable]),
        "must_flag_docs_per_event": _dist([len(r["must_flag_docs"]) for r in scorable]),
        "unit_types": dict(sum((Counter(r["unit_types"]) for r in rows), Counter())),
        "label_sections_in_dest_doc_share": _share(
            sum(r["sections_in_dest_doc"] for r in scorable), sum(len(r["must_flag_sections"]) for r in scorable)
        ),
        "events_with_every_label_in_dest_doc": sum(
            r["sections_in_dest_doc"] == len(r["must_flag_sections"]) for r in scorable
        ),
        "events_with_not_to_change_units": sum(r["not_to_change_units"] > 0 for r in rows),
        "old_value": {
            "scorable_events_with_old_value": len(with_old),
            "old_value_in_document_md": sum(r["old_value"]["in_document_md"] for r in with_old),
            "label_units_holding_it_share": _share(sum(r["old_value"]["units_holding_it"] for r in with_old), n_units),
            "label_sections_holding_it_share": _share(
                sum(r["old_value"]["sections_holding_it"] for r in with_old), n_secs
            ),
            "string_search_recall_mean": _mean(r["old_value"]["string_search"]["recall"] for r in with_old),
            "string_search_precision_mean": _mean(r["old_value"]["string_search"]["precision"] for r in with_old),
            "string_search_recall_1_events": sum(r["old_value"]["string_search"]["recall"] == 1 for r in with_old),
            "kb_sections_holding_it_per_event": _dist([r["old_value"]["kb_sections_holding_it"] for r in with_old]),
            "chars": _dist([r["old_value"]["chars"] for r in with_old]),
        },
    }
    if scope:
        inside = [r for r in rows if r["dest_doc_id"].startswith(scope)]
        labels = [s for r in inside for s in r["must_flag_sections"]]
        out["scope"] = {
            "prefix": scope,
            "events_with_dest_inside": len(inside),
            "of_them_scorable": sum(bool(r["must_flag_sections"]) for r in inside),
            "their_label_sections": len(labels),
            "their_label_sections_inside_share": _share(
                sum(units[s]["doc_id"].startswith(scope) for s in labels), len(labels)
            ),
        }
    return out


def run(corpus: Path, incoming: Path, split: str, kb_prefix: str, id_prefix: str, scope: str | None) -> dict[str, Any]:
    units = {u["unit_id"]: u for u in read_jsonl(corpus / "units.jsonl")}
    sections_text = {uid: norm(u["text"]) for uid, u in units.items() if u["unit_type"] == "section"}
    events = load_events(incoming, split, kb_prefix, id_prefix)
    rows = [audit_event(e, units, sections_text) for e in events]
    return {
        "split": split,
        "corpus": {"units": len(units), "sections": len(sections_text)},
        "summary": summarise(rows, units, scope),
        "events": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", type=Path, required=True, help="folder with units.jsonl (output/<run_id>/corpus)")
    ap.add_argument("--incoming", type=Path, required=True, help="<dataset>/eval/incoming_documents")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--kb-prefix", default="kubernetes/docs/", help="prefix of document_path_in_kb")
    ap.add_argument("--id-prefix", default="content/en/docs/", help="dataset.yaml id_prefix")
    ap.add_argument("--scope", default=None, help="doc_id prefix to report separately, e.g. content/en/docs/concepts/")
    ap.add_argument("--out", type=Path, default=None, help="write the full report (with one row per event) here")
    a = ap.parse_args()
    report = run(a.corpus, a.incoming, a.split, a.kb_prefix, a.id_prefix, a.scope)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "events"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

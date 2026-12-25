"""Scores of a pilot run: one results line per event against that event's expected.json.

Everything is at section level: `must_flag_units` and `related_units_not_to_change` are block ids and are lifted to
the section holding them (`audit_events.section_of`); sections of the page the document is uploaded to never count.

Per event:
- recall and precision of the whole returned list against the must-flag sections, recall@5/10/20. Whole-list
  precision depends on how many sections a run returns, so compare runs by precision@5/10/20 (hits in the first k,
  over k, events with labels only);
- false alarms: not-to-change sections that were returned (a section that is also must-flag is not one);
- document recall against `must_flag_documents`;
- the predicted classification against `expected_classification`.

A value that cannot be computed for an event is None and left out of the mean: recall without labels (additive
events), precision when nothing was returned, false alarms without not-to-change units. Each mean says how many
events it is over. Intervals are 95 % percentile bootstrap intervals, resampling events.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from typing import Any

from impact.audit_events import section_of
from impact.pilot import doc_id_of

CLASSES = ("additive", "superseding", "conflicting")
KS = (5, 10, 20)
MEANS = ("recall", "precision", *(f"{m}@{k}" for m in ("recall", "precision") for k in KS), "doc_recall",
         "false_alarms", "false_alarm_share", "returned")  # fmt: skip
GROUPS = ("split", "expected_classification", "label_quality")
NO_ANSWER = "none"


def _doc(section: str) -> str:
    return section.split("#", 1)[0]


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def score_event(event: dict[str, Any], result: dict[str, Any], units: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """`event`: a pilot event with `expected`; `result`: its results line (`affected`: ranked `unit_id`s, and
    `classification` when the classifier ran); `units`: the base corpus's units by id."""
    exp = event["expected"]
    dest = doc_id_of(exp["document_path_in_kb"])

    def lift(ids: Sequence[str]) -> set[str]:
        return {s for u in ids if (s := section_of(units, u)) is not None and _doc(s) != dest}

    gold = lift(exp.get("must_flag_units") or ())
    quiet_all = lift(exp.get("related_units_not_to_change") or ())
    quiet = quiet_all - gold
    gold_docs = {doc_id_of(p) for p in exp.get("must_flag_documents") or ()} - {dest}
    ranked = list(dict.fromkeys(a["unit_id"] for a in result["affected"]))
    hits = [s in gold for s in ranked]
    row: dict[str, Any] = {
        "event_id": event["event_id"],
        **{g: exp.get(g) for g in GROUPS},
        "returned": len(ranked),
        "gold": len(gold),
        "recall": _share(sum(hits), len(gold)),
        "precision": _share(sum(hits), len(ranked)),
        **{f"recall@{k}": _share(sum(hits[:k]), len(gold)) for k in KS},
        # over k, not over what was returned, and on labelled events only: the same for a short and a long list
        **{f"precision@{k}": sum(hits[:k]) / k if gold else None for k in KS},
        "doc_recall": _share(len(gold_docs & {_doc(s) for s in ranked}), len(gold_docs)),
        "false_alarms": len(quiet & set(ranked)) if quiet else None,
        "false_alarm_share": _share(len(quiet & set(ranked)), len(quiet)),
        "not_to_change_also_must_flag": len(quiet_all & gold),
        "classified": "classification" in result,
        "predicted": result.get("classification"),
    }
    return row


def _f1(rows: Sequence[dict[str, Any]], cls: str) -> float | None:
    """F1 of one class; None when the class is neither expected nor predicted in `rows`."""
    tp = sum(r["expected_classification"] == cls and r["predicted"] == cls for r in rows)
    expected = sum(r["expected_classification"] == cls for r in rows)
    predicted = sum(r["predicted"] == cls for r in rows)
    return 2 * tp / (expected + predicted) if expected + predicted else None


def stats(rows: Sequence[dict[str, Any]]) -> dict[str, float | None]:
    """Every reported number of `rows` as one flat dict (the statistic the bootstrap repeats)."""
    out: dict[str, float | None] = {}
    for m in MEANS:
        vals = [r[m] for r in rows if r[m] is not None]
        out[m] = sum(vals) / len(vals) if vals else None
    judged = [r for r in rows if r["classified"]]
    if judged:
        out["accuracy"] = sum(r["predicted"] == r["expected_classification"] for r in judged) / len(judged)
        f1s = {c: _f1(judged, c) for c in CLASSES}
        out.update({f"f1_{c}": v for c, v in f1s.items()})
        present = [v for v in f1s.values() if v is not None]
        out["macro_f1"] = sum(present) / len(present) if present else None
    return out


def bootstrap(
    rows: Sequence[dict[str, Any]], statistic: Callable[[Sequence[dict[str, Any]]], dict[str, float | None]],
    seed: int, n: int = 2000,
) -> dict[str, list[float] | None]:  # fmt: skip
    """95 % percentile interval of every value of `statistic`, resampling `rows` with replacement. A resample in
    which a value cannot be computed is left out for that value."""
    rng = random.Random(seed)
    seen: dict[str, list[float]] = {}
    for _ in range(n):
        for k, v in statistic(rng.choices(rows, k=len(rows))).items():
            if v is not None:
                seen.setdefault(k, []).append(v)
    out: dict[str, list[float] | None] = {}
    for k, vals in seen.items():
        vals.sort()
        out[k] = [round(vals[int(0.025 * len(vals))], 4), round(vals[max(int(0.975 * len(vals)) - 1, 0)], 4)]
    return out


def confusion(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """expected -> predicted -> events; `none` = the classifier gave no usable answer."""
    table = {e: dict.fromkeys((*CLASSES, NO_ANSWER), 0) for e in CLASSES}
    for r in rows:
        if r["classified"] and r["expected_classification"] in table:
            pred = r["predicted"] if r["predicted"] in CLASSES else NO_ANSWER
            table[r["expected_classification"]][pred] += 1
    return table


def summarise(rows: Sequence[dict[str, Any]], seed: int = 13) -> dict[str, Any]:
    if not rows:
        return {"events": 0}
    point, ci = stats(rows), bootstrap(rows, stats, seed)
    out: dict[str, Any] = {"events": len(rows), "events_with_labels": sum(r["gold"] > 0 for r in rows)}
    for k, v in point.items():
        n = sum(r[k] is not None for r in rows) if k in MEANS else sum(r["classified"] for r in rows)
        out[k] = {"value": None if v is None else round(v, 4), "ci95": ci.get(k) if v is not None else None, "n": n}
    if any(r["classified"] for r in rows):
        out["confusion"] = confusion(rows)
    return out


def summarise_all(rows: Sequence[dict[str, Any]], seed: int = 13) -> dict[str, Any]:
    """`all`, then one summary per value of split, expected_classification and label_quality."""
    out: dict[str, Any] = {"all": summarise(rows, seed)}
    for g in GROUPS:
        for value in sorted({str(r[g]) for r in rows}):
            out[f"{g}={value}"] = summarise([r for r in rows if str(r[g]) == value], seed)
    return out


# ---------------------------------------------------------------- markdown

COLUMNS = ("recall", "precision", "recall@5", "recall@10", "recall@20", "precision@5", "precision@10", "precision@20",
           "doc_recall", "false_alarms", "returned",
           "accuracy", "macro_f1", "f1_additive", "f1_superseding", "f1_conflicting")  # fmt: skip


def _cell(s: dict[str, Any], key: str) -> str:
    m = s.get(key)
    if not m or m["value"] is None:
        return "-"
    ci = f" [{m['ci95'][0]:.2f}, {m['ci95'][1]:.2f}]" if m.get("ci95") else ""
    return f"{m['value']:.2f}{ci} (n={m['n']})"


def _table(rows: dict[str, dict[str, Any]], first: str) -> list[str]:
    cols = [c for c in COLUMNS if any(c in s for s in rows.values())]
    lines = [f"| {first} | events | labelled | " + " | ".join(cols) + " |", "|" + "---|" * (len(cols) + 3)]
    for name, s in rows.items():
        if not s["events"]:
            continue
        cells = " | ".join(_cell(s, c) for c in cols)
        lines.append(f"| {name} | {s['events']} | {s['events_with_labels']} | {cells} |")
    return lines


def markdown(summaries: dict[str, dict[str, Any]]) -> str:
    """`summaries`: run name -> `summarise_all` output. One comparison table (every run, all events), then each
    run's breakdown and confusion matrix."""
    out = ["# Pilot scores", "", "Mean over events [95 % bootstrap interval] (n = events the mean is over). "
           "Section level; recall over events with labels.", "", "## All events", ""]  # fmt: skip
    out += _table({name: s["all"] for name, s in summaries.items()}, "run")
    for name, s in summaries.items():
        out += ["", f"## {name}", "", *_table(s, "group")]
        if "confusion" in s["all"]:
            head = (*CLASSES, NO_ANSWER)
            out += ["", "Confusion (rows expected, columns predicted):", "", "| | " + " | ".join(head) + " |",
                    "|" + "---|" * (len(head) + 1)]  # fmt: skip
            out += [
                f"| {e} | " + " | ".join(str(row[p]) for p in head) + " |" for e, row in s["all"]["confusion"].items()
            ]
    return "\n".join(out) + "\n"

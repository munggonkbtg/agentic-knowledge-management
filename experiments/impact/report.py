"""report.md from a results folder of run_impact.py (summary.json + rows.jsonl).

Sections: the run; every method on all scorable events (recall@k with the 95 % bootstrap interval at k = 10, MRR,
document recall, precision@10); the same on the human-checked events; recall@10 by event type; and for each method
the events it misses most (lowest recall@10, then lowest reciprocal rank), with the fact and the missed sections.
Graph variants are many when tuning; the tables list every method, the misses only the non-graph methods and the
best graph and dest variant per base method (by recall@10 on the `--worst-query` kind).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from impact.audit_events import read_jsonl
from impact.harness import KS, bootstrap_interval, by_cluster

PAIRED = ("recall@10", "recall@50", "reciprocal_rank")
FLIPS = 10_000  # sign flips of the paired test


def _f(x: Any) -> str:
    return "–" if x is None else f"{x:.3f}"


def _ci(s: dict[str, Any], m: str) -> str:
    lo, hi = s.get(m + "_ci95") or (None, None)
    return f"{_f(s.get(m))} ({_f(lo)}–{_f(hi)})"


def _table(summary: dict[str, Any], group: str) -> list[str]:
    head = [
        "method / query",
        "events",
        "recall@10 (95%)",
        *(f"recall@{k} (95%)" for k in KS if k != 10),
        "MRR (95%)",
        "doc_recall@10",
        "precision@10",
    ]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, groups in summary.items():
        s = groups[group]
        if not s.get("events"):
            continue
        cells = [
            name,
            str(s["events"]),
            _ci(s, "recall@10"),
            *(_ci(s, f"recall@{k}") for k in KS if k != 10),
            _ci(s, "reciprocal_rank"),
            _f(s["doc_recall@10"]),
            _f(s["precision@10"]),
        ]
        out.append("| " + " | ".join(cells) + " |")
    return out


def strongest_baseline(summary: dict[str, Any], query: str) -> str | None:
    """The method without a graph (no `+` in its name) with the best recall@10 on `query`, ties by MRR, then name."""
    base = {k.rsplit("/", 1)[0]: g["all"] for k, g in summary.items() if "+" not in k and k.endswith(f"/{query}")}
    base = {m: s for m, s in base.items() if s.get("events")}
    return max(sorted(base), key=lambda m: (base[m]["recall@10"], base[m]["reciprocal_rank"]), default=None)


def sign_flip_p(diffs: Sequence[float], seed: int) -> float:
    """Two-sided paired randomisation test of a zero mean difference: under the null, each event's sign is arbitrary."""
    d = np.asarray(diffs, dtype=np.float64)
    signs = np.random.default_rng(seed).choice((-1.0, 1.0), size=(FLIPS, len(d)))
    hits = np.abs(signs @ d) >= abs(d.sum()) - 1e-9  # equal sums must count whatever the rounding
    return float((hits.sum() + 1) / (FLIPS + 1))


def _paired(summary: dict[str, Any], rows: Sequence[dict[str, Any]], seed: int) -> list[str]:
    """Every method against the strongest baseline of its query kind, on the same events."""
    by: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for r in rows:
        by.setdefault((r["method"], r["query"]), {})[r["event_id"]] = r
    head = ["method / query", "baseline", *(f"{m} difference (95%), p, better / worse" for m in PAIRED)]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for (method, query), mine in by.items():
        best = strongest_baseline(summary, query)
        if best is None or method == best:
            continue
        cells = [f"{method}/{query}", best]
        for m in PAIRED:
            d = [r[m] - by[best, query][e][m] for e, r in mine.items()]
            clusters = [r.get("cluster") or e for e, r in mine.items()]
            lo, hi = bootstrap_interval(d, seed, clusters=clusters)
            up, down = sum(x > 0 for x in d), sum(x < 0 for x in d)
            # the signs of one cluster flip together: its events are not independent
            p = sign_flip_p([sum(g) for g in by_cluster(d, clusters) or [[x] for x in d]], seed)
            cells.append(f"{sum(d) / len(d):+.3f} ({lo:+.3f}..{hi:+.3f}), p={p:.4f}, {up} / {down}")
        out.append("| " + " | ".join(cells) + " |")
    return out


def _by_type(summary: dict[str, Any]) -> list[str]:
    types = sorted({t for g in summary.values() for t in g["by_type"]})
    out = ["| method / query | " + " | ".join(types) + " |", "|---|" + "---|" * len(types)]
    first = next(iter(summary.values()), None)
    if first is not None:
        out.append(
            "| (events) | " + " | ".join(str(first["by_type"].get(t, {}).get("events", 0)) for t in types) + " |"
        )
    for name, groups in summary.items():
        out.append(f"| {name} | " + " | ".join(_f(groups["by_type"].get(t, {}).get("recall@10")) for t in types) + " |")
    return out


def _rule(r: dict[str, Any] | None) -> str:
    if r is None:
        return "not reached"
    if r["kind"] == "score":
        return f"score >= {r['tau']:.4f}"
    if r["kind"] == "rank":
        return f"top {r['k']}"
    return f"top {r['k']}, embed >= {r['tau']:.2f}"


def _false_alarms(fa: dict[str, Any]) -> list[str]:
    """Decision 114: one row per method, query and rule; recall at the cut-off next to what it flags."""
    head = [
        "method / query",
        "rule",
        "cut-off",
        "recall",
        "precision",
        "flagged (labelled events)",
        "flagged per no-gold event (95%)",
        "none flagged",
        *(f"flagged per no-gold event at R={r}" for r in ("0.6", "0.9")),
    ]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, rules in fa["methods"].items():
        for kind, m in rules.items():
            sens = m.get("sensitivity", {})
            later = [_f(sens.get(r, {}).get("no_gold_flagged_mean")) for r in ("0.6", "0.9")]
            if m["cutoff"] is None:
                cells = [name, kind, "not reached", f"(all ranked: {_f(m['recall_all_ranked'])})", "–", "–", "–", "–"]
                out.append("| " + " | ".join([*cells, *later]) + " |")
                continue
            sc, ng = m["scorable"], m["no_gold"]["all"]
            lo, hi = ng.get("flagged_mean_ci95") or (None, None)
            share = ng.get("none_flagged_share")
            cells = [
                name,
                kind,
                _rule(m["cutoff"]),
                _f(sc["recall"]),
                _f(sc["precision"]),
                _f(sc["flagged_mean"]),
                f"{_f(ng.get('flagged_mean'))} ({_f(lo)}–{_f(hi)})",
                "–" if share is None else f"{share:.0%}",
            ]
            out.append("| " + " | ".join([*cells, *later]) + " |")
    return out


def _shown_methods(summary: dict[str, Any], query: str) -> list[str]:
    """Non-graph methods, plus the best graph and the best dest variant of each base method on `query`."""
    names = sorted({k.rsplit("/", 1)[0] if k.endswith(("/full", "/diff")) else k for k in summary})
    plain = [n for n in names if "+" not in n]
    best: dict[str, tuple[float, str]] = {}
    for n in names:
        if "+" in n and f"{n}/{query}" in summary:
            r = summary[f"{n}/{query}"]["all"].get("recall@10") or 0.0
            b = n.split("+", 1)[0] + ("+dest" if "+dest:" in n else "+ledger" if "+ledger/" in n else "+graph")
            if b not in best or (r, n) > best[b]:
                best[b] = (r, n)
    return plain + [n for _, n in sorted(best.values(), key=lambda x: x[1])]


def _worst(rows: Sequence[dict[str, Any]], method: str, query: str, n: int) -> list[str]:
    mine = [r for r in rows if r["method"] == method and r["query"] == query]
    mine.sort(key=lambda r: (r["recall@10"], r["reciprocal_rank"], -r["gold_sections"], r["event_id"]))
    out = [f"### {method} / {query}", ""]
    if not mine:
        return [*out, "(no rows)", ""]
    for r in mine[:n]:
        missed = [
            f"`{s}` (rank {k if k is not None else 'none'})" for s, k in r["gold_ranks"].items() if k is None or k > 10
        ]
        out.append(
            f"- **{r['event_id']}** ({r['upload_as']}, {r['classification']}, {r['label_quality']}): "
            f"recall@10 {_f(r['recall@10'])}, RR {_f(r['reciprocal_rank'])}, {r['gold_sections']} labelled sections"
        )
        if r.get("fact"):
            out.append(f"  - fact: {r['fact']}")
        out.append(f"  - missed in top 10: {', '.join(missed) if missed else 'none'}")
        out.append(f"  - top 3: {', '.join(f'`{s}`' for s in r['top'][:3])}")
    return [*out, ""]


def render(report: dict[str, Any], rows: Sequence[dict[str, Any]], worst: int, query: str) -> str:
    summary, seed = report["summary"], report.get("seed", 13)
    lines = [
        "# Impact finding: results",
        "",
        f"Split `{report['split']}`; {report['sections']} sections; {report['events']} events, "
        f"{report['scorable_events']} with labels (the others are not scored); "
        f"{report['events_with_a_diff_query']} events have a `diff` query different from `full`.",
        "",
        "Every number is a mean over events. recall@k: share of an event's labelled sections in the top k. "
        "doc_recall@k: share of its labelled documents with a section in the top k. MRR: mean reciprocal rank of "
        "the first labelled section. "
        f"Interval: 95 % bootstrap over events (seed {seed}).",
        "",
        "Graph variants are named `<base>+<edges>/n<seeds>/h<hops>/d<decay>`; the graph is the knowledge base "
        "before the upload, reached from the base method's best sections (experiments/impact/graph.py).",
        "",
    ]
    where = ("code_commit", "dataset_commit", "config", "config_sha256", "seed", "embedding_model", "depends_model")
    lines += [*(f"- {k}: `{report[k]}`" for k in where if report.get(k) is not None), ""]
    if report.get("methods"):
        lines += ["Method settings:", "", "```json", json.dumps(report["methods"], indent=1), "```", ""]
    lines += ["## All scorable events", "", *_table(summary, "all"), ""]
    lines += [
        "## Paired against the strongest baseline without a graph",
        "",
        "Baseline: the best recall@10 among the methods without a graph, on this split and query. Difference: method "
        f"minus baseline, mean over the same events, 95 % bootstrap interval. p: two-sided sign-flip test, {FLIPS} "
        "flips, not corrected for the number of comparisons.",
        "",
        *_paired(summary, rows, seed),
        "",
    ]
    lines += ["## Human-checked labels only", "", *_table(summary, "human_checked"), ""]
    lines += ["## recall@10 by event type (source | upload_as | classification)", "", *_by_type(summary), ""]
    fa = report.get("false_alarms")
    if fa:
        no_gold = report["events"] - report["scorable_events"]
        lines += [
            f"## False alarms at a cut-off (target mean recall {fa['target_recall']}; {fa['cutoffs_from']})",
            "",
            f"A cut-off turns a ranking into flags, chosen on dev (docs/false_alarm_metric.md). `score`: embed "
            f"cosine threshold; `rank`: the top k (such a method always flags k); `gate`: the top k with an embed "
            f"cosine at least the threshold. Recall, precision and flagged on the {report['scorable_events']} "
            f"labelled events; flagged per event and none flagged on the {no_gold} events with no gold, where every "
            "flag is a false alarm.",
            "",
            *_false_alarms(fa),
            "",
        ]
    lines += [f"## Events missed most ({query} query)", ""]
    for m in _shown_methods(summary, query):
        lines += _worst(rows, m, query, worst)
    return "\n".join(lines).rstrip() + "\n"


def write_report(results: Path, worst: int = 10, query: str = "diff") -> Path:
    report = json.loads((results / "summary.json").read_text(encoding="utf-8"))
    rows = read_jsonl(results / "rows.jsonl")
    path = results / "report.md"
    path.write_text(render(report, rows, worst, query), encoding="utf-8", newline="\n")
    return path

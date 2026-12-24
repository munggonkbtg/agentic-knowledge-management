"""Second-tier labels (two AI judges, agreed units only) as gold for run_impact.py, and a per-fact table of a run.

The labels are per fact and per block; run_impact.py scores per event and per section. `build` writes one
`--gold-file` per tier:
- t1: sections with a unit both judges call T1 (the section states the old value);
- t2: sections with an agreed T2 unit and no T1 unit (must change, value not stated). T1 sections leave the
  candidates, so the run measures finding dependents only;
- t1_t2: both.
A section that is not gold but has a unit the judges disagree on (or a mixed-role unit) leaves the candidates: its
answer is unknown. A section no judge saw stays a candidate and counts as not affected, so `table` prints
judged@10: the share of a method's ten best that a judge saw. Only the `primary` population, and of each fact only
its value-changing events.

The labels are provisional (agreement of two models, no person has checked them) and private: write the gold
files and the runs made with them outside this repository.

    python experiments/impact/second_tier_gold.py build --config config/exp_impact.yaml \
        --pilot ../kms-dataset/kubernetes/eval/rq1_second_tier/ai_pilot_v2/internal --out <private folder>
    python experiments/impact/second_tier_gold.py table --rows <run>/rows.jsonl [--gold-file <gold_t2.jsonl>]

`table` averages a fact's events first (they share labels), then resamples facts. Without `--gold-file` every
event is its own unit. `<set>~rand<i>` methods are averaged into one `<set>~rand` row.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # experiments/

from depgraph.core.files import read_jsonl  # noqa: E402
from impact.audit_events import section_of  # noqa: E402
from impact.harness import bootstrap_interval  # noqa: E402
from impact.report import sign_flip_p  # noqa: E402

T1, T2 = "agreed_must_update_T1", "agreed_must_update_T2"
# agreed_should_review: both judges are unsure, so the answer is as unknown as a disagreement (none in the dev pilot)
UNKNOWN = (
    "disagreement_requires_review",
    "mixed_role_requires_adjudication",
    "agreed_should_review",
    "agreed_cannot_judge",
)
SHOWN = ("recall@5", "recall@10", "recall@20", "reciprocal_rank", "doc_recall@10", "judged@10")


def tiers(statuses_by_section: dict[str, set[str]]) -> dict[str, set[str]]:
    """Section ids by tier, from the statuses of each section's units."""
    out: dict[str, set[str]] = {"t1": set(), "t2": set(), "unknown": set()}
    for s, st in statuses_by_section.items():
        if T1 in st:
            out["t1"].add(s)
        elif T2 in st:
            out["t2"].add(s)
        elif st.intersection(UNKNOWN):
            out["unknown"].add(s)
    return out


def build(a: argparse.Namespace) -> int:
    from depgraph.core.config import load_config
    from impact.harness import KnowledgeBase

    units = KnowledgeBase.load(load_config(a.config).layout.corpus).units
    facts = {f["fact_id"]: f for f in read_jsonl(a.pilot / "facts.jsonl")}
    by_fact: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    lost = 0
    for r in read_jsonl(a.pilot / "private_agreement" / "provisional_consensus.jsonl"):
        if r["population"] != "primary":
            continue
        sec = section_of(units, r["unit_id"])
        if sec is None:
            lost += 1  # a block directly under the page: the harness has no section to rank for it
            continue
        by_fact[r["fact_id"]][sec].add(r["status"])
    a.out.mkdir(parents=True, exist_ok=True)
    rows: dict[str, list[dict[str, Any]]] = {"t1": [], "t2": [], "t1_t2": []}
    for fact_id, secs in sorted(by_fact.items()):
        t = tiers(secs)
        plans = {
            "t1": (t["t1"], t["unknown"]),
            "t2": (t["t2"], t["unknown"] | t["t1"]),
            "t1_t2": (t["t1"] | t["t2"], t["unknown"]),
        }
        for event_id in facts[fact_id]["value_event_ids"]:
            for name, (gold, drop) in plans.items():
                rows[name].append(
                    {
                        "event_id": event_id,
                        "fact_id": fact_id,
                        "gold": sorted(gold),
                        "drop": sorted(drop),
                        "judged": sorted(secs),
                    }
                )
        print(fact_id, {k: len(v) for k, v in t.items()}, "judged sections", len(secs))
    for name, got in rows.items():
        (a.out / f"gold_{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in got), encoding="utf-8")
    print(f"{len(by_fact)} facts, {len(rows['t1'])} events; {lost} units without a section were left out")
    return 0


def _ci(vals: list[float], seed: int) -> str:
    lo, hi = bootstrap_interval(vals, seed)
    return f"{sum(vals) / len(vals):+.3f} ({lo:+.3f}..{hi:+.3f}), p={sign_flip_p(vals, seed):.3f}"


def table(a: argparse.Namespace) -> int:
    gold = {r["event_id"]: r for r in read_jsonl(a.gold_file)} if a.gold_file else {}
    # (method, query) -> unit (fact, or event) -> metric -> values of its events
    cells: dict[tuple[str, str], dict[str, dict[str, list[float]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list))
    )
    for r in read_jsonl(a.rows):
        g = gold.get(r["event_id"])
        if g is not None:
            seen = set(g["judged"]) | set(g["gold"])
            r["judged@10"] = sum(s in seen for s in r["top"]) / max(len(r["top"]), 1)
        unit = g["fact_id"] if g is not None else r["event_id"]
        method = re.sub(r"~rand\d+", "~rand", r["method"])  # the controls of one edge set become one row
        for m in SHOWN:
            if m in r:
                cells[(method, r["query"])][unit][m].append(float(r[m]))
    mean = {k: {u: {m: sum(v) / len(v) for m, v in ms.items()} for u, ms in us.items()} for k, us in cells.items()}
    shown = [m for m in SHOWN if gold or m != "judged@10"]
    head = ["method / query", "units", *shown, f"{a.metric} vs {a.baseline}", f"{a.metric} vs its ~rand"]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for (method, query), us in mean.items():
        units = sorted(us)

        def diff(other: str, units: list[str] = units, us: dict[str, dict[str, float]] = us, q: str = query) -> str:
            them = mean.get((other, q))
            if them is None or sorted(them) != units:
                return ""
            return _ci([us[u][a.metric] - them[u][a.metric] for u in units], a.seed)

        vals = [f"{sum(us[u][m] for u in units) / len(units):.3f}" for m in shown]
        lo, hi = bootstrap_interval([us[u][a.metric] for u in units], a.seed)
        vals[shown.index(a.metric)] += f" ({lo:.3f}..{hi:.3f})"
        rand = re.sub(r"^([^/]+)", r"\1~rand", method) if "~rand" not in method else ""
        out.append(
            "| "
            + " | ".join(
                [
                    f"{method} / {query}",
                    str(len(units)),
                    *vals,
                    diff(a.baseline) if method != a.baseline else "",
                    diff(rand) if rand else "",
                ]
            )
            + " |"
        )
    text = "\n".join(out) + "\n"
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--config", type=Path, required=True)
    b.add_argument("--pilot", type=Path, required=True, help="the pilot's internal/ folder")
    b.add_argument("--out", type=Path, required=True)
    t = sub.add_parser("table")
    t.add_argument("--rows", type=Path, required=True)
    t.add_argument("--gold-file", type=Path)
    t.add_argument("--baseline", default="rrf")
    t.add_argument("--metric", default="recall@10", choices=SHOWN)
    t.add_argument("--seed", type=int, default=13)
    t.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    return build(a) if a.cmd == "build" else table(a)


if __name__ == "__main__":
    raise SystemExit(main())

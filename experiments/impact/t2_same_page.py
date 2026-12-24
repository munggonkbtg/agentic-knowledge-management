"""T2 sections on the same page as a T1 section: how many each method finds. Reads rows.jsonl of runs made with
`run_impact.py --gold-file gold_t1_t2.jsonl` (second_tier_gold.py build) and the matching gold_t1.jsonl.

A gold section is T1 when gold_t1.jsonl has it, otherwise T2; a T2 section is "same page" when its page also holds
a T1 section of that event. Found = rank <= k. Events of one fact share labels, so shares are averaged per fact
before the paired test (sign-flip, bootstrap: g3_analysis.py). NOEDGE<i> controls are averaged into one row.

    python experiments/impact/t2_same_page.py --gold-t1 <gold_t1.jsonl> --rows <run>/rows.jsonl [<run>/rows.jsonl ...]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # experiments/

from impact.g3_analysis import compare, holm, mean  # noqa: E402

GROUPS = ("t1", "t2_same", "t2_other")
KS = (10, 20, 50)


def page(section: str) -> str:
    return section.split("#", 1)[0]


def split_gold(ranks: dict[str, int | None], t1: set[str]) -> dict[str, list[str]]:
    """Gold sections of one event by group."""
    pages = {page(s) for s in ranks if s in t1}
    out: dict[str, list[str]] = {g: [] for g in GROUPS}
    for s in ranks:
        out["t1" if s in t1 else "t2_same" if page(s) in pages else "t2_other"].append(s)
    return out


def cell(ranks: dict[str, int | None], t1: set[str], section: str, k: int) -> str:
    """For a same-page T2 section: was a T1 section of its page found, and was it found."""

    def hit(s: str) -> bool:
        return (ranks[s] or k + 1) <= k

    t1_hit = any(hit(s) for s in ranks if s in t1 and page(s) == page(section))
    return f"T1 {'found' if t1_hit else 'missed'}, T2 {'found' if hit(section) else 'missed'}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--rows", type=Path, nargs="+", required=True)
    ap.add_argument("--gold-t1", type=Path, required=True)
    ap.add_argument("--query", default="diff")
    ap.add_argument("--baseline", default="rrf")
    ap.add_argument("--main", nargs="*", default=[], help="methods whose test against the baseline goes into Holm")
    a = ap.parse_args(argv)
    gold = {r["event_id"]: r for r in map(json.loads, a.gold_t1.read_text(encoding="utf-8").splitlines())}
    found: dict[str, Counter[tuple[str, int]]] = defaultdict(Counter)  # method -> (group, k) -> sections found
    total: dict[str, Counter[str]] = defaultdict(Counter)
    cells: dict[str, Counter[str]] = defaultdict(Counter)
    share: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))  # method -> fact -> per event
    events: dict[str, set[str]] = defaultdict(set)
    seen: set[tuple[str, str]] = set()
    for path in a.rows:
        for r in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            if r["query"] != a.query or (r["method"], r["event_id"]) in seen:
                continue
            seen.add((r["method"], r["event_id"]))
            g = gold[r["event_id"]]
            ranks: dict[str, Any] = r["gold_ranks"]
            t1 = set(g["gold"])
            groups = split_gold(ranks, t1)
            method = re.sub(r"NOEDGE\d+", "NOEDGE", r["method"])
            for name, secs in groups.items():
                total[method][name] += len(secs)
                for k in KS:
                    found[method][name, k] += sum((ranks[s] or k + 1) <= k for s in secs)
            for s in groups["t2_same"]:
                cells[method][cell(ranks, t1, s, 10)] += 1
            if groups["t2_same"]:
                events[method].add(r["event_id"])
                share[method][g["fact_id"]].append(mean([float((ranks[s] or 11) <= 10) for s in groups["t2_same"]]))
    n = {
        m: max(1, len({x for x, _ in seen if re.sub(r"NOEDGE\d+", "NOEDGE", x) == m})) for m in total
    }  # control samples
    print(f"query={a.query}; sections are counted once per event; a NOEDGE row is the mean of its samples\n")
    print("| method | events with same-page T2 | " + " | ".join(f"{g} found@{k}" for g in GROUPS for k in KS) + " |")
    print("|---|---|" + "---|" * (len(GROUPS) * len(KS)))
    for m in total:
        vals = [f"{found[m][g, k] / n[m]:.1f} / {total[m][g] / n[m]:.0f}" for g in GROUPS for k in KS]
        print(f"| {m} | {len(events[m])} | " + " | ".join(vals) + " |")
    names = sorted({c for cs in cells.values() for c in cs})
    print("\n| method | " + " | ".join(names) + " |\n|---|" + "---|" * len(names))
    for m, cs in cells.items():
        print(f"| {m} | " + " | ".join(f"{cs[c] / n[m]:.1f}" for c in names) + " |")
    base = {f: mean(v) for f, v in share[a.baseline].items()}
    print(f"\nshare of same-page T2 found@10, mean per fact ({len(base)} facts), method vs {a.baseline}")
    tests = []
    for m in share:
        if m == a.baseline:
            continue
        mine = {f: mean(v) for f, v in share[m].items()}
        assert sorted(mine) == sorted(base), m
        t = compare(m, [mine[f] for f in sorted(base)], [base[f] for f in sorted(base)])
        if m in a.main:
            tests.append(t)
    if tests:
        holm(tests)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

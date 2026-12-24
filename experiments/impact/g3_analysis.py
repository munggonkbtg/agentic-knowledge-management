"""Statistics for the G3 (within-document DEPENDS) runs: reads results/2026-12-24-g3-*, prints the comparisons the
plan fixed before the runs. Paired sign-flip test and bootstrap interval over events, Holm over the 4 main pairs.

    python experiments/impact/g3_analysis.py
"""

from __future__ import annotations

import json
import random
import re
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

R = Path(__file__).parent / "results"
G3 = Path(__file__).parent / "edges_g3"
Rows = dict[str, dict[str, dict[str, Any]]]


def load(name: str, query: str = "diff") -> Rows:
    out: Rows = defaultdict(dict)
    for line in (R / f"2026-12-24-g3-{name}" / "rows.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["query"] == query:
            out[r["method"]][r["event_id"]] = r
    return out


def mean(v: list[float]) -> float:
    return sum(v) / len(v)


def signflip(d: list[float], n: int = 20000, seed: int = 13) -> float:
    rng = random.Random(seed)
    obs = abs(mean(d))
    hits = sum(abs(mean([x if rng.random() < 0.5 else -x for x in d])) >= obs - 1e-12 for _ in range(n))
    return (hits + 1) / (n + 1)


def boot(d: list[float], n: int = 5000, seed: int = 13) -> tuple[float, float]:
    rng = random.Random(seed)
    m = sorted(mean(rng.choices(d, k=len(d))) for _ in range(n))
    return m[int(0.025 * n)], m[int(0.975 * n) - 1]


def col(rows: Rows, method: str, key: str, events: list[str]) -> list[float]:
    return [rows[method][e][key] for e in events]


def control(rows: Rows, pattern: str, key: str, events: list[str]) -> list[float]:
    """Per-event mean over the methods whose name matches `pattern` (the 5 NOEDGE samples)."""
    ms = [m for m in rows if re.fullmatch(pattern, m)]
    assert len(ms) == 5, (pattern, ms)
    return [mean([rows[m][e][key] for m in ms]) for e in events]


def compare(label: str, a: list[float], b: list[float]) -> tuple[str, float]:
    d = [x - y for x, y in zip(a, b, strict=True)]
    lo, hi = boot(d)
    p = signflip(d) if any(d) else 1.0
    mde = 2.8 * statistics.stdev(d) / len(d) ** 0.5  # smallest difference seen with 80% power at 5%
    better, worse = sum(x > 0 for x in d), sum(x < 0 for x in d)
    print(f"{label:58s} {mean(a):.3f} vs {mean(b):.3f}  d {mean(d):+.3f} [{lo:+.3f},{hi:+.3f}] p {p:.3f}"
          f"  +{better}/-{worse}  MDE {mde:.3f}")
    return label, p


def holm(tests: list[tuple[str, float]]) -> None:
    order = sorted(tests, key=lambda t: t[1])
    worst = 0.0
    for i, (label, p) in enumerate(order):
        worst = max(worst, min(1.0, p * (len(order) - i)))
        print(f"  Holm {label:56s} p {p:.3f} -> {worst:.3f}")


def main() -> None:
    depends = [json.loads(x) for x in (G3 / "edges_depends_within.jsonl").read_text(encoding="utf-8").splitlines()]
    touched = {e["source"] for e in depends} | {e["target"] for e in depends}
    pages = {s.split("#")[0] for s in touched}

    d1, d2, d3 = load("D1-cross"), load("D2-controls"), load("D3-baselines")
    d0 = load("D0-repro")
    ev = sorted(d1["rrf"])
    gold = [s for e in ev for s in d1["rrf"][e]["gold_ranks"]]
    print(f"cross-document dev: {len(ev)} events, {len(gold)} labelled sections; a DEPENDS edge touches "
          f"{sum(s in touched for s in gold)} of them ({mean([float(s in touched) for s in gold]):.0%}); "
          f"{sum(s.split('#')[0] in pages for s in gold)} are on a page with DEPENDS edges")

    main_m, tail = "grrf:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9", "/n5/h2/d0.9"
    k = "recall@10"
    print("\n== cross-document, recall@10 (main pairs a-c)")
    tests = [
        compare("a main vs RRF", col(d1, main_m, k, ev), col(d1, "rrf", k, ev)),
        compare("b main vs same graph without DEPENDS", col(d1, main_m, k, ev),
                col(d1, "grrf:REFERENCES+RELATED" + tail, k, ev)),
        compare("c main vs NOEDGE control (mean of 5)", col(d1, main_m, k, ev),
                control(d2, r"grrf:REFERENCES\+RELATED\+NOEDGE\d" + re.escape(tail), k, ev)),
    ]
    print("== cross-document, other")
    for key in ("recall@50", "reciprocal_rank", "doc_recall@10"):
        compare(f"main vs RRF, {key}", col(d1, main_m, key, ev), col(d1, "rrf", key, ev))
    term, both = "grrf:REFERENCES+RELATED,TERM" + tail, "grrf:REFERENCES+RELATED+DEPENDS,TERM" + tail
    compare("DEPENDS walk vs TERM ranker", col(d1, main_m, k, ev), col(d0, term, k, ev))
    compare("DEPENDS + TERM vs TERM alone", col(d1, both, k, ev), col(d0, term, k, ev))
    compare("WINDOW in place of DEPENDS vs RRF", col(d2, "grrf:REFERENCES+RELATED+WINDOW" + tail, k, ev),
            col(d1, "rrf", k, ev))
    s = "/n5/h2/d0.9/w1.0/sum"
    compare("score sum: +DEPENDS vs without", col(d1, "rrf+dest:REFERENCES+RELATED+DEPENDS" + s, k, ev),
            col(d1, "rrf+dest:REFERENCES+RELATED" + s, k, ev))
    compare("PageRank on the graph with DEPENDS vs RRF", col(d3, "rrf+ppr:REFERENCES+RELATED+DEPENDS/n5", k, ev),
            col(d1, "rrf", k, ev))
    compare("LEDGER ranking (DEPENDS within only) vs RRF", col(d3, "rrf+ledger/n5", k, ev), col(d1, "rrf", k, ev))
    print("== cross-document, groups (main vs RRF)")
    groups = {
        "labelled section touches DEPENDS": [e for e in ev if any(g in touched for g in d1["rrf"][e]["gold_ranks"])],
        "hard (RRF recall@10 < 1)": [e for e in ev if d1["rrf"][e][k] < 1],
    }
    for name, sub in groups.items():
        compare(f"{name} (n={len(sub)})", col(d1, main_m, k, sub), col(d1, "rrf", k, sub))

    w, wc = load("D4-within"), load("D4-within-controls")
    cases = sorted(w["bm25"])
    wgold = [s for c in cases for s in w["bm25"][c]["gold_ranks"]]
    print(f"\nwithin-document dev: {len(cases)} cases, {len(wgold)} labelled sections; a DEPENDS edge touches "
          f"{sum(x in touched for x in wgold)} of them")
    print("== within-document, recall@3 (main pair d)")
    k3, sm = "recall@3", "/h2/d0.9/w1.0/sum"
    tests.append(compare("d RRF + DEPENDS (n5) vs BM25", col(w, "rrf+dest:DEPENDS/n5" + sm, k3, cases),
                         col(w, "bm25", k3, cases)))
    print("== within-document, other")
    for base in ("bm25", "rrf"):
        for n in ("n0", "n5"):
            m = f"{base}+dest:DEPENDS/{n}{sm}"
            compare(f"{m[:32]} vs {base}", col(w, m, k3, cases), col(w, base, k3, cases))
            compare(f"{m[:32]} vs NOEDGE control", col(w, m, k3, cases),
                    control(wc, re.escape(base) + r"\+dest:NOEDGE\d/" + n + re.escape(sm), k3, cases))
    compare("bm25+dest:DEPENDS/n0 vs BM25, MRR", col(w, "bm25+dest:DEPENDS/n0" + sm, "reciprocal_rank", cases),
            col(w, "bm25", "reciprocal_rank", cases))
    compare("LEDGER ranking (bm25, n5) vs BM25", col(w, "bm25+ledger/n5", k3, cases), col(w, "bm25", k3, cases))
    compare("nearest section vs BM25", col(w, "nearest", k3, cases), col(w, "bm25", k3, cases))

    print("\n== Holm over the 4 main pairs")
    holm(tests)

    fa = json.loads((R / "2026-12-24-g3-D5-false-alarms" / "summary.json").read_text())["false_alarms"]["methods"]
    print("\n== sections flagged per event at recall 0.8 (diff query)")
    for m in ("rrf/diff", main_m + "/diff"):
        print(f"  {m:55s} {fa[m]['rank']['cutoff']['k']}")


if __name__ == "__main__":
    main()

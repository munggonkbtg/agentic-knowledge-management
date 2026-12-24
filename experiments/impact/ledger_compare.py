"""Tables that sit next to LEDGER's Table 4 (token budget) and Table 9 (progressive edge types), from the dev runs
results/2026-12-24-ledger-*. No LLM is called: this measures which labelled sections reach the context, not edits.

    python experiments/impact/ledger_compare.py
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from g3_analysis import compare, mean

R = Path(__file__).parent / "results"
BUDGETS = (500, 1000, 1500, 2000, 3000, 5000, 10000)
Rows = dict[str, dict[str, dict[str, Any]]]


def load(name: str, query: str = "diff") -> Rows:
    out: Rows = defaultdict(dict)
    for line in (R / f"2026-12-24-ledger-{name}" / "rows.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["query"] == query:
            out[r["method"]][r["event_id"]] = r
    return out


def col(rows: Rows, method: str, key: str) -> list[float]:
    return [rows[method][e][key] for e in sorted(rows[method])]


def budget_table(rows: Rows, methods: dict[str, str]) -> None:
    print(f"{'':44s}" + "".join(f"{b:>7d}" for b in BUDGETS) + "   tokens to hold every label (median)")
    for label, m in methods.items():
        need = [r["tokens_all_found"] for r in rows[m].values() if r["tokens_all_found"] is not None]
        tail = f"{statistics.median(need):8.0f}  ({len(need)}/{len(rows[m])} events ranked every label)"
        print(f"{label:44s}" + "".join(f"{mean(col(rows, m, f'recall@{b}t')):7.3f}" for b in BUDGETS) + tail)


def edge_table(rows: Rows, methods: dict[str, str], keys: tuple[str, ...]) -> None:
    for label, m in methods.items():
        print(f"{label:58s}" + "".join(f"  {k} {mean(col(rows, m, k)):.3f}" for k in keys))


def main() -> None:
    kinds = ["CONTAINS", "CONTAINS+RELATED", "CONTAINS+RELATED+DEPENDS", "CONTAINS+RELATED+DEPENDS+REFERENCES"]

    c = load("L2-budget-cross")
    print("== cross-document dev (93 events): recall when the ranking is packed into a token budget")
    ours, ledger = "grrf:REFERENCES+RELATED,TERM/n5/h2/d0.9", "rrf+ledger/n5"
    budget_table(c, {
        "BM25": "bm25",
        "RRF": "rrf",
        "LEDGER ranking, impact direction, 5 targets": ledger,
        "LEDGER ranking, both directions, 5 targets": "rrf+ledger~both/n5",
        "LEDGER ranking, impact direction, 3 targets": "rrf+ledger/n3",
        "score sum, REFERENCES+RELATED": "rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum",
        "RRF + graph ranker with DEPENDS": "grrf:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9",
        "RRF + graph rankers REF+REL, TERM (ours)": ours,
    })  # fmt: skip
    for b in (1500, 3000):
        k = f"recall@{b}t"
        compare(f"budget {b}: ours vs LEDGER ranking", col(c, ours, k), col(c, ledger, k))
        compare(f"budget {b}: ours vs RRF", col(c, ours, k), col(c, "rrf", k))
        compare(f"budget {b}: LEDGER ranking vs RRF", col(c, ledger, k), col(c, "rrf", k))

    w = load("L2-budget-within")
    print("\n== within-document dev (32 cases): recall within a token budget; the changed section is the target")
    budget_table(w, {
        "BM25": "bm25",
        "RRF": "rrf",
        "nearest section": "nearest",
        "LEDGER ranking (BM25), target only": "bm25+ledger/n0",
        "LEDGER ranking (BM25), both directions": "bm25+ledger~both/n0",
        "LEDGER ranking (RRF), target only": "rrf+ledger/n0",
        "BM25 + DEPENDS walk, target only": "bm25+dest:DEPENDS/n0/h2/d0.9/w1.0/sum",
    })  # fmt: skip
    for b in (500, 1500):
        k = f"recall@{b}t"
        compare(f"budget {b}: LEDGER (BM25) vs BM25", col(w, "bm25+ledger/n0", k), col(w, "bm25", k))

    e = load("L3-edges-cross")
    keys = ("recall@10", "recall@1500t", "recall@50")
    print("\n== cross-document dev: edge types added one at a time (LEDGER's Table 9 order)")
    edge_table(e, {"RRF, no graph": "rrf"}, keys)
    edge_table(e, {f"LEDGER ranking  {k}": f"rrf+ledger[{k}]/n5" for k in kinds}, keys)
    edge_table(e, {f"LEDGER both ways {k}": f"rrf+ledger~both[{k}]/n5" for k in kinds}, keys)
    edge_table(e, {f"RRF + graph ranker {k}": f"grrf:{k}/n5/h2/d0.9" for k in kinds}, keys)
    full = f"rrf+ledger[{kinds[-1]}]/n5"
    compare(
        "LEDGER all four kinds vs CONTAINS only",
        col(e, full, "recall@10"),
        col(e, f"rrf+ledger[{kinds[0]}]/n5", "recall@10"),
    )
    compare("LEDGER all four kinds vs RRF", col(e, full, "recall@10"), col(e, "rrf", "recall@10"))

    x = load("L3-edges-within")
    keys = ("recall@3", "recall@500t", "reciprocal_rank")
    print("\n== within-document dev: edge types added one at a time")
    edge_table(x, {"BM25, no graph": "bm25", "RRF, no graph": "rrf"}, keys)
    edge_table(x, {f"LEDGER (BM25, target only) {k}": f"bm25+ledger[{k}]/n0" for k in kinds}, keys)
    edge_table(x, {f"LEDGER (BM25, both ways)   {k}": f"bm25+ledger~both[{k}]/n0" for k in kinds}, keys)
    full = f"bm25+ledger[{kinds[-1]}]/n0"
    compare(
        "LEDGER all four kinds vs CONTAINS only",
        col(x, full, "recall@3"),
        col(x, f"bm25+ledger[{kinds[0]}]/n0", "recall@3"),
    )
    compare("LEDGER all four kinds vs BM25", col(x, full, "recall@3"), col(x, "bm25", "recall@3"))


if __name__ == "__main__":
    main()

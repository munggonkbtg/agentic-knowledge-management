"""Control edges for G3's within-document DEPENDS, made from a COPY of G3's judgement rows (never the run output).

G3 judged every ordered pair of sections of one page within a window; DEPENDS are the pairs it accepted. Shuffling
edge ends (`shuffled_edges`) barely changes edges that stay inside one page, so the controls here are:

- NOEDGE<i>: as many judged pairs the LLM REJECTED as there are DEPENDS edges, with the same number per window
  distance and the judged direction. Differs from DEPENDS only in what the LLM chose.
- WINDOW: every judged pair, accepted or not: "near each other on the page", no LLM choice at all.

Rows are `{edge_type, source, target}`, read with `run_impact.py --extra-edges` and walked like DEPENDS.

    python experiments/impact/g3_controls.py --judgements experiments/impact/edges_g3/depends_within_judgements.jsonl \
        --out experiments/impact/edges_g3
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any


def control_edges(rows: list[dict[str, Any]], samples: int, seed: int) -> dict[str, list[dict[str, str]]]:
    """Kind -> edges. `rows`: G3 judgement rows (`source`, `target`, `outcome`, `window_distance`)."""

    def edge(kind: str, r: dict[str, Any]) -> dict[str, str]:
        return {"edge_type": kind, "source": r["source"], "target": r["target"]}

    rows = sorted(rows, key=lambda r: (r["source"], r["target"]))  # the sample does not depend on the file order
    want = Counter(r["window_distance"] for r in rows if r["outcome"] == "edge")
    rejected: dict[Any, list[dict[str, Any]]] = {d: [] for d in want}
    for r in rows:
        if r["outcome"] == "no" and r["window_distance"] in rejected:
            rejected[r["window_distance"]].append(r)
    out = {"WINDOW": [edge("WINDOW", r) for r in rows]}
    rng = random.Random(seed)
    for i in range(1, samples + 1):
        kind = f"NOEDGE{i}"
        out[kind] = [edge(kind, r) for d in sorted(want) for r in rng.sample(rejected[d], want[d])]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="g3_controls")
    ap.add_argument("--judgements", type=Path, required=True, help="a copy of depends_within_judgements.jsonl")
    ap.add_argument("--out", type=Path, required=True, help="folder for <kind>.jsonl")
    ap.add_argument("--samples", type=int, default=5)
    ap.add_argument("--seed", type=int, default=13)
    a = ap.parse_args(argv)
    rows = [json.loads(line) for line in a.judgements.read_text(encoding="utf-8").splitlines() if line.strip()]
    a.out.mkdir(parents=True, exist_ok=True)
    for kind, edges in control_edges(rows, a.samples, a.seed).items():
        path = a.out / f"{kind.lower()}.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in edges), encoding="utf-8")
        print(f"{path}: {len(edges)} edges")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

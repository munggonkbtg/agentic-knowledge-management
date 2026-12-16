"""AI-03: precision and agreement of the two reviewers.

    python docs/qa/upload_decisions/ai03/score.py ai03_R1.csv ai03_R2.csv

The files are the ones `review.html` downloads. "unsure" is left out of a precision and counts as its own answer in
kappa."""

from __future__ import annotations

import csv
import math
import sys

QUESTIONS = ("a_depends_on_b", "quotes_support_edge")
ANSWERS = ("yes", "no", "unsure")
PAIRS = 14


def wilson(k: int, n: int, z: float = 1.96) -> str:
    """95 % Wilson interval, as in experiments/judge_check.py."""
    if not n:
        return "-"
    p, d = k / n, 1 + z * z / n
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    mid = (p + z * z / (2 * n)) / d
    return f"{mid - half:.2f}-{mid + half:.2f}"


def kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa; None when both gave one and the same answer to every pair (it is then undefined)."""
    n = len(a)
    seen = sum(x == y for x, y in zip(a, b, strict=True)) / n
    chance = sum(a.count(v) * b.count(v) for v in ANSWERS) / (n * n)
    return None if chance == 1 else (seen - chance) / (1 - chance)


def read(path: str) -> dict[str, dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = {r["row"]: r for r in csv.DictReader(f)}
    bad = [f"row {i} {q}" for i in map(str, range(1, PAIRS + 1)) for q in QUESTIONS
           if rows.get(i, {}).get(q) not in ANSWERS]  # fmt: skip
    if bad or len(rows) != PAIRS:
        sys.exit(f"{path}: needs an answer for every pair; missing or wrong: {bad or len(rows)}")
    return rows


def main(one: str, two: str) -> None:
    r1, r2 = read(one), read(two)
    if r1["1"]["reviewer"] == r2["1"]["reviewer"]:
        sys.exit("both files come from the same reviewer code")
    for q in QUESTIONS:
        a, b = ([r[i][q] for i in r1] for r in (r1, r2))
        k = kappa(a, b)
        print(f"\n{q}")
        for name, x in (("reviewer 1", a), ("reviewer 2", b)):
            yes, n = x.count("yes"), x.count("yes") + x.count("no")
            print(f"  {name}: {yes}/{n} yes, 95 % CI {wilson(yes, n)}, unsure {x.count('unsure')}")
        both = sum(x == y == "yes" for x, y in zip(a, b, strict=True))
        print(f"  both yes: {both}/{PAIRS}, 95 % CI {wilson(both, PAIRS)}")
        print(f"  kappa: {'undefined (one answer throughout)' if k is None else round(k, 2)}")
        print("  to discuss:", [i for i, x, y in zip(r1, a, b, strict=True) if x != y] or "none")


if __name__ == "__main__":
    assert kappa(["yes", "no"], ["yes", "no"]) == 1 and kappa(["yes", "yes", "no", "no"], ["yes", "no"] * 2) == 0
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])

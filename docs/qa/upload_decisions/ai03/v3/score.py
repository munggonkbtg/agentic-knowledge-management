"""AI-03, second round: does prompt v3 quote better evidence than v1?

    python docs/qa/upload_decisions/ai03/v3/score.py ai03_round2_R1.csv ai03_round2_R2.csv

The files are the ones `review.html` downloads; key.csv says which prompt each item came from. "unsure" is left out of a
precision and of the paired comparison, and counts as its own answer in kappa."""

from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from score import ANSWERS, kappa, wilson  # noqa: E402  (the first round's score.py)
from score import read as read_round1  # noqa: E402

Q = "quotes_support_edge"


def rows_of(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read(path: str, key: list[dict[str, str]]) -> tuple[str, dict[tuple[str, str], str]]:
    """Reviewer code and {(prompt, row): answer}."""
    rows = {r["item"]: r for r in rows_of(Path(path))}
    bad = [k["item"] for k in key if rows.get(k["item"], {}).get(Q) not in ANSWERS]
    if bad or len(rows) != len(key):
        sys.exit(f"{path}: needs one answer for each of the {len(key)} items; missing or wrong: {bad or len(rows)}")
    codes = {r["reviewer"] for r in rows.values()}
    if len(codes) != 1:
        sys.exit(f"{path}: needs one reviewer code, has {sorted(codes)}")
    return codes.pop(), {(k["prompt"], k["row"]): rows[k["item"]][Q] for k in key}


def sign_test(better: int, worse: int) -> float:
    """Two-sided exact McNemar p over the pairs whose answer changed."""
    n = better + worse
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(better, worse) + 1)) / 2**n)


def main(one: str, two: str) -> None:
    key = rows_of(HERE / "key.csv")
    (c1, r1), (c2, r2) = read(one, key), read(two, key)
    if c1 == c2:
        sys.exit("both files come from the same reviewer code")
    pairs = {p: [k["row"] for k in key if k["prompt"] == p] for p in ("v1", "v3")}
    both = sorted(set(pairs["v1"]) & set(pairs["v3"]), key=int)

    for p, rows in pairs.items():
        rows = sorted(rows, key=int)
        print(f"\n{p}: quotes support the edge ({len(rows)} pairs)")
        a, b = ([r[p, i] for i in rows] for r in (r1, r2))
        for code, x in ((c1, a), (c2, b)):
            yes, n = x.count("yes"), x.count("yes") + x.count("no")
            print(f"  {code}: {yes}/{n} yes, 95 % CI {wilson(yes, n)}, unsure {x.count('unsure')}")
        agreed = sum(x == y == "yes" for x, y in zip(a, b, strict=True))
        print(f"  both yes: {agreed}/{len(rows)}, 95 % CI {wilson(agreed, len(rows))}")
        k = kappa(a, b)
        print(f"  kappa: {'undefined (one answer throughout)' if k is None else round(k, 2)}")
        print("  to discuss: pairs", [i for i, x, y in zip(rows, a, b, strict=True) if x != y] or "none")

    print(f"\npaired: the {len(both)} pairs with quotes from both prompts")
    for code, r in ((c1, r1), (c2, r2)):
        sure = [i for i in both if "unsure" not in (r["v1", i], r["v3", i])]
        better = [i for i in sure if (r["v1", i], r["v3", i]) == ("no", "yes")]
        worse = [i for i in sure if (r["v1", i], r["v3", i]) == ("yes", "no")]
        print(
            f"  {code}: v1 {sum(r['v1', i] == 'yes' for i in sure)}/{len(sure)} yes, "
            f"v3 {sum(r['v3', i] == 'yes' for i in sure)}/{len(sure)} yes; better with v3 {better or 'none'}, "
            f"worse with v3 {worse or 'none'}, exact p {sign_test(len(better), len(worse)):.2f}; "
            f"left out as unsure {len(both) - len(sure)}"
        )

    old = [read_round1(str(HERE.parent / f"ai03_{c}.csv")) for c in ("R1", "R2")]
    lost = sorted(set(pairs["v1"]) - set(pairs["v3"]), key=int)
    true = [i for i in pairs["v1"] if all(o[i]["a_depends_on_b"] == "yes" for o in old)]
    print(f"\nno edge from v3: pairs {lost or 'none'}")
    for i in lost:
        print(f"  pair {i}: A depends on B in round 1: " + ", ".join(o[i]["a_depends_on_b"] for o in old))
    print(f"  dropped among the {len(true)} pairs both round 1 reviewers called true: {len(set(lost) & set(true))}")


if __name__ == "__main__":
    assert sign_test(0, 0) == 1 and sign_test(6, 0) == 2 / 64 and sign_test(1, 1) == 1
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])

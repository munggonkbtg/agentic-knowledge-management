"""DEPENDS gold set, part A: check the reviewers' files, measure agreement and write the gold labels.

    PYTHONPATH=src python docs/qa/depends_gold/gold.py practice practice_*.csv
    PYTHONPATH=src python docs/qa/depends_gold/gold.py merge --out DIR A?_A??.csv [adjudicate_J01.csv]

merge: the answer two of three reviewers gave is the label. Where no two said the same yes or no, it writes
DIR/adjudicate.html for the adjudicator; run it again with that file to get DIR/gold.csv. --no-adjudicator labels those
items unsure instead, which leaves them out of precision and recall."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from build import EVERYONE, FORMS, HERE, render, sheet

ANSWERS = ("yes", "no", "unsure")
ADJUDICATORS = ["J01", "J02"]
THAI = {"ใช่": "yes", "ไม่ใช่": "no", "ไม่แน่ใจ": "unsure"}


def rows_of(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV from the form or saved by a spreadsheet: Excel may change the encoding and the delimiter and add
    empty rows."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp874", errors="replace")  # Excel on a Thai Windows; only notes hold Thai
    head = text.split("\n", 1)[0]
    rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=head.count))
    return [r for r in rows if (r.get("item") or "").strip()]


def form_data(name: str) -> dict:
    html = (HERE / "send" / f"{name}.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'id="data">(.*?)</script>', html, re.DOTALL)[1])


def read(path: Path, items: list[str] | None, codes: list[str]) -> tuple[str, dict[str, str]]:
    """Reviewer code and {item: answer}; stops on a file that is not one whole form from one known reviewer."""
    rows = rows_of(path)
    who = {(r.get("reviewer") or "").strip() for r in rows}
    if len(who) != 1 or not who <= set(codes):
        sys.exit(f"{path}: needs one reviewer code out of {codes}, has {sorted(map(str, who))}")
    got = {r["item"].strip(): (r.get("depends") or "").strip().lower() for r in rows}
    got = {i: THAI.get(a, a) for i, a in got.items()}
    wrong = sorted(i for i, a in got.items() if a not in ANSWERS)
    if wrong or len(got) != len(rows) or (items is not None and set(got) != set(items)):
        sys.exit(f"{path}: answers missing, repeated or wrong (bad answers: {wrong}; {len(got)} items)")
    return who.pop(), got


def fleiss(votes: list[list[str]]) -> float | None:
    """Fleiss' kappa, the same number of votes on every item; None when only one answer was ever given."""
    n = len(votes[0])
    counts = [Counter(v) for v in votes]
    seen = sum(sum(c * c for c in k.values()) - n for k in counts) / (len(votes) * n * (n - 1))
    share = sum(counts, Counter())
    chance = sum((c / (len(votes) * n)) ** 2 for c in share.values())
    return None if chance == 1 else (seen - chance) / (1 - chance)


def majority(votes: list[str]) -> str | None:
    """yes or no when at least two said so, else None (for the adjudicator)."""
    return next((a for a in ("yes", "no") if votes.count(a) >= 2), None)


def show(k: float | None) -> str:
    return "undefined (one answer throughout)" if k is None else f"{k:.2f}"


def practice(files: list[Path]) -> None:
    items = [i["item"] for i in form_data("practice")["items"]]
    answers = dict(read(f, items, EVERYONE) for f in files)
    if len(answers) != len(files) or len(files) < 2:
        sys.exit("needs at least two files, one per reviewer code")
    with open(HERE / "private" / "practice_key.csv", encoding="utf-8-sig", newline="") as f:
        key = {r["item"]: r["earlier_label"] for r in csv.DictReader(f)}
    print(f"{len(answers)} reviewers, Fleiss kappa {show(fleiss([[a[i] for a in answers.values()] for i in items]))}")
    for who, a in sorted(answers.items()):
        print(f"  {who}: same as the earlier label {sum(a[i] == key[i] for i in items)}/{len(items)}")
    print("to discuss (item: earlier label, answers):")
    for i in items:
        c = Counter(a[i] for a in answers.values())
        if c[key[i]] < len(answers):
            print(f"  {i}: {key[i]}, {dict(c)}")


def merge(files: list[Path], out: Path, no_adjudicator: bool = False) -> None:
    by_form: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    ruled: dict[str, str] = {}
    for f in files:
        if f.name.startswith("adjudicate"):
            ruled = read(f, None, ADJUDICATORS)[1]
            continue
        form = next((n for n in FORMS if f.name.startswith(f"{n}_")), None)
        if form is None:
            sys.exit(f"{f}: the name does not start with a form ({', '.join(FORMS)})")
        who, a = read(f, [i["item"] for i in form_data(form)["items"]], FORMS[form])
        if who in by_form[form]:
            sys.exit(f"{f}: a second file from {who}")
        by_form[form][who] = a
    missing = [c for form, codes in FORMS.items() for c in codes if c not in by_form[form]]
    if missing:
        sys.exit(f"still waiting for {missing}")
    votes = {i: [a[i] for a in by_form[form].values()] for form in FORMS for i in next(iter(by_form[form].values()))}
    for form in FORMS:
        print(f"{form}: Fleiss kappa {show(fleiss([v for i, v in votes.items() if i.startswith(form)]))}")
    same = sum(len(set(v)) == 1 for v in votes.values())
    open_items = [i for i, v in votes.items() if majority(v) is None]
    print(f"all three the same: {same}/{len(votes)}; for the adjudicator: {len(open_items)}")
    out.mkdir(parents=True, exist_ok=True)
    by = "adjudicator"
    if no_adjudicator:
        if ruled:
            sys.exit("--no-adjudicator and an adjudicator's file exclude each other")
        ruled, by = dict.fromkeys(open_items, "unsure"), "nobody"
    if not ruled and open_items:
        shown = [i for form in FORMS for i in form_data(form)["items"] if i["item"] in open_items]
        render("adjudicate", ADJUDICATORS, shown, out / "adjudicate.html")
        sheet("J01", shown, out / "adjudicate_J01.csv")
        print(
            f"send {out / 'adjudicate.html'} or adjudicate_J01.csv (the same items) to the adjudicator, then run merge "
            "again with the filled file added"
        )
        return
    if set(ruled) != set(open_items):
        sys.exit("the adjudicator's file does not cover exactly the open items")
    sample = json.loads((HERE / "private" / "sample.json").read_text(encoding="utf-8"))
    with open(out / "gold.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "stratum", "source", "target", "page", "weight", "votes", "label", "decided_by"])
        for s in sample:
            v = votes[s["item"]]
            label = majority(v)
            w.writerow([*(s[k] for k in ("item", "stratum", "source", "target", "page", "weight")), "|".join(v),
                        label or ruled[s["item"]], "majority" if label else by])  # fmt: skip
    print(f"{out / 'gold.csv'}: {dict(Counter(majority(v) or ruled[i] for i, v in votes.items()))}")


if __name__ == "__main__":
    # the worked example of Fleiss (1971): 10 subjects, 14 raters, kappa 0.210
    table = ["00005e", "026420", "003560", "039200", "228110", "770000", "326300", "253220", "652100", "022370"]
    table[0] = "0000e0"
    assert round(fleiss([[str(k) for k, c in enumerate(r) for _ in range(int(c, 16))] for r in table]), 3) == 0.210
    assert majority(["yes", "no", "yes"]) == "yes" and majority(["yes", "no", "unsure"]) is None
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("practice").add_argument("files", type=Path, nargs="+")
    m = sub.add_parser("merge")
    m.add_argument("files", type=Path, nargs="+")
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--no-adjudicator", action="store_true")
    args = ap.parse_args()
    practice(args.files) if args.cmd == "practice" else merge(args.files, args.out, args.no_adjudicator)

"""Judge answers of the dependent check (prompts/dependent_check_v1.md) -> labels, with the quotes checked by code.

Reads <pool>/key.jsonl and <pool>/out*/fact_NN.csv (one `out` folder per judge: `out` or `out_<judge>`), and the
section texts of the base run's corpus. A grade 1 / 2 whose quote is not found in its section becomes grade 0
(`quote_missing`). Rows with unknown or repeated item ids are reported and dropped; items without a row stay unjudged.

Label per item: `must_review` (grade 2, value not stated), `must_flag_gap` (the section states the value but the
dataset's must_flag_units do not have it), `relies` (grade 1), `no`. With two judges only items they agree on get a
label; the others are `disagree` (for a person).

    python experiments/impact/dependent_merge.py --config config/exp_impact.yaml --pool <pool> --out <labels.jsonl>
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from depgraph.core.config import load_config
from depgraph.core.files import read_jsonl
from depgraph.pipeline.depends import quote_found


def label_of(grade: int, states: bool) -> str:
    if states:
        return "must_flag_gap"
    return {2: "must_review", 1: "relies"}.get(grade, "no")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--pool", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()

    cfg = load_config(a.config)
    text = {
        u["unit_id"]: " > ".join(u["heading_path"]) + "\n" + u["text"]
        for u in read_jsonl(cfg.corpus_dir / "units.jsonl")
        if u["unit_type"] == "section"
    }
    key = {r["item_id"]: r for r in read_jsonl(a.pool / "key.jsonl")}
    answers: dict[str, dict[str, dict]] = defaultdict(dict)  # item -> judge -> answer
    problems: Counter[str] = Counter()
    for folder in sorted(p for p in a.pool.iterdir() if p.is_dir() and p.name.startswith("out")):
        judge = folder.name[4:] or "judge"
        for path in sorted(folder.glob("fact_*.csv")):
            with path.open(encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    item = (row.get("item_id") or "").strip()
                    if item not in key or judge in answers[item]:
                        problems["unknown_or_repeated_item"] += 1
                        continue
                    try:
                        grade = int(row["grade"])
                    except (KeyError, TypeError, ValueError):
                        problems["bad_grade"] += 1
                        continue
                    quote = row.get("quote") or ""
                    missing = grade > 0 and not quote_found(quote, text[key[item]["section"]])
                    problems["quote_missing"] += missing
                    answers[item][judge] = {
                        "grade": 0 if missing else grade,
                        "states_old_value": (row.get("states_old_value") or "").strip().lower() == "yes"
                        and not missing,
                        "quote": quote,
                        "reason": row.get("reason") or "",
                        "quote_missing": missing,
                    }

    rows = []
    for item, by_judge in sorted(answers.items()):
        if not by_judge:
            continue
        labels = {j: label_of(v["grade"], v["states_old_value"]) for j, v in by_judge.items()}
        rows.append(
            {
                **key[item],
                "label": labels.popitem()[1] if len(set(labels.values())) == 1 else "disagree",
                "judges": by_judge,
            }
        )
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

    by_source: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        for s in {s.split("/")[0] for s in r["pool_sources"]}:  # bm25/full and bm25/diff count once
            by_source[s][r["label"]] += 1
    facts = {r["fact_id"] for r in rows}
    print(
        json.dumps(
            {
                "facts_judged": len(facts),
                "items_judged": len(rows),
                "items_unjudged": len(key) - len(rows),
                "labels": dict(Counter(r["label"] for r in rows)),
                "facts_with_must_review": len({r["fact_id"] for r in rows if r["label"] == "must_review"}),
                "problems": dict(problems),
                "by_pool_source": {k: dict(v) for k, v in sorted(by_source.items())},
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

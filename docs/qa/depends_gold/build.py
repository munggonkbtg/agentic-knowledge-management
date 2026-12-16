"""DEPENDS gold set, part A: draw the 300 pairs and the 20 practice pairs, and write the forms. No LLM is called.

    PYTHONPATH=src python docs/qa/depends_gold/build.py

send/ holds what reviewers get; private/ holds the sample, the practice labels and the lock. The draw is fixed by SEED
and by the input hashes in private/lock.json: a rebuild that would change the sample stops instead."""

from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "experiments"))
from depgraph.shared.depends import page_title, window_pairs  # noqa: E402
from judge_check import GOLD, load_gold, read_jsonl  # noqa: E402

SEED = 20261217
RUN = REPO / "output" / "exp-impact-01"
WINDOW, MIN_TOKENS = 5, 20  # as in config/data.yaml: the pairs G3 really judges
PER_STRATUM = 150
FORMS = {f"A{i + 1}": [f"A{3 * i + k:02d}" for k in (1, 2, 3)] for i in range(4)}
EVERYONE = [c for codes in FORMS.values() for c in codes] + [f"B{k:02d}" for k in range(1, 7)]
SHOWN = ("a_page", "a_heading", "a_text", "b_page", "b_heading", "b_text")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page(doc_id: str) -> str:
    return doc_id.split("#")[0].removeprefix("content/en/docs/")


def used_pages() -> set[str]:
    """Pages a prompt was written from or a label was given on."""
    used = {page(p[k]) for p in read_jsonl(GOLD / "pairs.jsonl") for k in ("source", "target")}
    for run in ("data-01", "dev-pods-01"):
        used |= {page(n["doc_id"]) for n in read_jsonl(REPO / "output" / run / "nodes.jsonl")}
    return used


def pools(nodes: dict[str, dict]) -> dict[str, list[tuple[str, str]]]:
    used = used_pages()
    sections = [n for n in nodes.values() if n["node_type"] == "Section"]
    ok = {n["node_id"] for n in sections if n["n_tokens"] >= MIN_TOKENS and page(n["doc_id"]) not in used}
    within = [(a, b) for a, b, _ in window_pairs(sections, WINDOW, MIN_TOKENS)]
    linked = {
        (e["source"], e["target"])
        for e in read_jsonl(RUN / "edges_structural.jsonl")
        if e["edge_type"] == "REFERENCES"
        and e["cross_document"]
        # a "What's next" link list says read on, not needs; judge_check.py misses the ones under a subheading
        and not re.search("whats-?next", e["source"].rsplit("#", 1)[-1])
    }
    return {k: sorted(p for p in set(v) if set(p) <= ok) for k, v in (("within", within), ("linked", linked))}


def draw(pool: list[tuple[str, str]], rng: random.Random) -> list[dict]:
    """Two stages: pages, then one pair from each, so that no page dominates. weight = 1 / chance of being drawn."""
    by_page = defaultdict(list)
    for a, b in pool:
        by_page[page(a)].append((a, b))
    out = []
    for p in rng.sample(sorted(by_page), PER_STRATUM):
        a, b = rng.choice(by_page[p])
        weight = len(by_page) / PER_STRATUM * len(by_page[p])
        out.append({"source": a, "target": b, "page": p, "weight": round(weight, 4)})
    return out


def render(form: str, codes: list[str], items: list[dict], out: Path) -> None:
    data = json.dumps({"form": form, "codes": codes, "items": items}, ensure_ascii=False)
    html = (HERE / "template.html").read_text(encoding="utf-8")
    assert html.count("__DATA__") == 1
    # a "</script>" inside a page must not end the data block
    out.write_text(html.replace("__DATA__", data.replace("<", "\\u003c")), encoding="utf-8")


def sheet(who: str, items: list[dict], out: Path) -> None:
    """The same items as a CSV to fill in with a spreadsheet, for one reviewer."""
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "reviewer", "A_heading", "A_text", "B_heading", "B_text", "depends", "note"])
        for i in items:
            # a leading space keeps a spreadsheet from reading "- x" or "=x" as a formula
            cells = (f"{i['a_page']} | {i['a_heading']}", i["a_text"], f"{i['b_page']} | {i['b_heading']}", i["b_text"])
            w.writerow([i["item"], who, *(" " + c if c[:1] in "=+-@" else c for c in cells), "", ""])


def main() -> None:
    nodes = {n["node_id"]: n for n in read_jsonl(RUN / "nodes.jsonl")}
    rng = random.Random(SEED)
    picked = []
    sizes = {}
    for stratum, pool in pools(nodes).items():
        sizes[stratum] = {"pairs": len(pool), "pages": len({page(a) for a, _ in pool})}
        picked += [{"stratum": stratum, **p} for p in draw(pool, rng)]
    sample, shown = [], {}
    for i, form in enumerate(FORMS):
        block = picked[i :: len(FORMS)]  # 75 pairs, the strata as even as they go
        rng.shuffle(block)
        shown[form] = []
        for k, p in enumerate(block, 1):
            a, b = nodes[p["source"]], nodes[p["target"]]
            sample.append({"item": f"{form}-{k:02d}", "form": form, **p})
            values = (
                x for n in (a, b) for x in (page_title(nodes, n["doc_id"]), " > ".join(n["heading_path"]), n["text"])
            )
            shown[form].append({"item": f"{form}-{k:02d}", **dict(zip(SHOWN, values, strict=True))})

    # practice: pairs people labelled before, so the coordinator has an answer to discuss; their pages are not in part A
    old = [r for r in load_gold(GOLD) if r["group"] in ("g3_window", "references")]
    practice = [
        r for label, n in (("yes", 8), ("no", 12)) for r in rng.sample([r for r in old if r["label"] == label], n)
    ]
    rng.shuffle(practice)

    text = json.dumps(sample, ensure_ascii=False, indent=1) + "\n"
    lock = {
        "seed": SEED,
        "frame": sizes,
        "sample_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "nodes_sha256": sha(RUN / "nodes.jsonl"),
        "edges_structural_sha256": sha(RUN / "edges_structural.jsonl"),
    }
    lock_file = HERE / "private" / "lock.json"
    if lock_file.exists() and json.loads(lock_file.read_text(encoding="utf-8")) != lock:
        sys.exit("the sample would change: private/lock.json holds another draw")
    lock_file.write_text(json.dumps(lock, indent=1) + "\n", encoding="utf-8")
    (HERE / "private" / "sample.json").write_text(text, encoding="utf-8")
    with open(HERE / "private" / "practice_key.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "earlier_label", "note", "pair_id"])
        w.writerows([f"P-{k:02d}", r["label"], r["note"], r["pair_id"]] for k, r in enumerate(practice, 1))
    items = [{"item": f"P-{k:02d}", **{c: r[c] for c in SHOWN}} for k, r in enumerate(practice, 1)]
    render("practice", EVERYONE, items, HERE / "send" / "practice.html")
    for form, codes in FORMS.items():
        render(form, codes, shown[form], HERE / "send" / f"{form}.html")
        for who in codes:
            (HERE / "send" / "csv").mkdir(exist_ok=True)
            sheet(who, shown[form], HERE / "send" / "csv" / f"{form}_{who}.csv")
    print(json.dumps(sizes))


if __name__ == "__main__":
    main()

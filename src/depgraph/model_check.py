"""Model check, step 1: the 30-pair sheet that humans label (docs/pilot_plan.md, "การทดสอบ model 30 คู่").

Pairs (seeded, directed "does A depend on B?"):
- `per_group` from G4 candidates (user -> definer, other document)
- `per_group` from G3 window pairs (same document, <= depends.window apart, either direction)
- `per_group` random ordered pairs of distinct sections (any document)
No pair appears twice. Sections shorter than `min_tokens` are left out: a title-only section gives a labeller
nothing to judge (decision recorded in docs/decisions.md).

Files in model_check/ (git-ignored; back them up, the labels are the gold set):
- pairs.jsonl       key: pair_id, group, source, target, matched_term, ... (NOT shown to labellers)
- sheet.csv         for labelling: pair_id, both sections' page/heading/text, question, label, note
- sheet_<name>.csv  one copy per reviewer when reviewers are given, for Cohen's kappa
The group and matched_term are kept out of the sheet so they cannot steer the label. Rows are shuffled.
An existing sheet that already has labels is never overwritten.
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Any

from .config import Config
from .depends import page_title
from .g3_depends_within import window_pairs
from .jsonl import read_jsonl, write_json
from .runinfo import now_utc

GROUPS = ("g4_candidate", "g3_window", "random")
QUESTION = ("Does A depend on B? If a reader saw only A, without B, would they miss a definition, fact, value or "
            "step that B explains? / ถ้าผู้อ่านเห็นแค่ A โดยไม่มี B จะเข้าใจหรือทำตาม A ได้ไม่ครบหรือไม่")
SHEET_COLS = ["pair_id", "a_page", "a_heading", "a_text", "b_page", "b_heading", "b_text", "question",
              "label", "note"]
LABELS = ("yes", "no", "unsure")


def sample_pairs(sections: list[dict], candidates: list[dict], window: int, per_group: int, seed: int,
                 min_tokens: int) -> list[dict[str, Any]]:
    ok = {s["node_id"] for s in sections if s["n_tokens"] >= min_tokens}
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    taken: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []

    def take(group: str, pool: list[dict[str, Any]]) -> None:
        pool = sorted((p for p in pool if p["source"] in ok and p["target"] in ok
                       and (p["source"], p["target"]) not in taken), key=lambda p: (p["source"], p["target"]))
        rng = random.Random(f"{seed}|model_check|{group}")
        for p in rng.sample(pool, min(per_group, len(pool))):
            taken.add((p["source"], p["target"]))
            out.append({"group": group, **p})

    take("g4_candidate", [{"source": c["source"], "target": c["target"], "matched_term": c["matched_term"],
                           "match": c["match"], "match_score": c["score"]} for c in candidates])
    take("g3_window", [{"source": a, "target": b, "window_distance": d}
                       for a, b, d in window_pairs(sections, window)])
    ids = sorted(ok)
    rng = random.Random(f"{seed}|model_check|random-pool")
    pool: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    while len(pool) < per_group * 20 and len(ids) > 1 and len(seen) < len(ids) * (len(ids) - 1):
        a, b = rng.sample(ids, 2)
        if (a, b) not in seen:
            seen.add((a, b))
            pool.append({"source": a, "target": b, "same_document": doc_of[a] == doc_of[b]})
    take("random", pool)

    rng = random.Random(f"{seed}|model_check|order")
    rng.shuffle(out)
    for i, p in enumerate(out, 1):
        p["pair_id"] = f"mc-{i:02d}"
    return out


def _has_labels(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open(encoding="utf-8-sig", newline="") as f:
        return any((r.get("label") or "").strip() for r in csv.DictReader(f))


def write_sheet(path: Path, pairs: list[dict], nodes: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel opens UTF-8 correctly
        w = csv.DictWriter(f, fieldnames=SHEET_COLS)
        w.writeheader()
        for p in pairs:
            a, b = nodes[p["source"]], nodes[p["target"]]
            w.writerow({"pair_id": p["pair_id"],
                        "a_page": page_title(nodes, a["doc_id"]), "a_heading": " > ".join(a["heading_path"]),
                        "a_text": a["text"],
                        "b_page": page_title(nodes, b["doc_id"]), "b_heading": " > ".join(b["heading_path"]),
                        "b_text": b["text"], "question": QUESTION, "label": "", "note": ""})


def build_sheet(cfg: Config, out_dir: Path, reviewers: list[str]) -> dict[str, Any]:
    run = cfg.out_dir
    for f in ("nodes.jsonl", "candidates.jsonl"):
        if not (run / f).exists():
            raise SystemExit(f"STOP: {run / f} not found; run g1 and `g4 --candidates-only` first")
    sheets = [out_dir / "sheet.csv"] + [out_dir / f"sheet_{r}.csv" for r in reviewers]
    labelled = [str(p) for p in sheets if _has_labels(p)]
    if labelled:
        raise SystemExit(f"STOP: these sheets already have labels and would be overwritten: {labelled}. "
                         "Move them away first.")

    nodes = {n["node_id"]: n for n in read_jsonl(run / "nodes.jsonl")}
    sections = [n for n in nodes.values() if n["node_type"] == "Section"]
    candidates = read_jsonl(run / "candidates.jsonl")
    mc = cfg.model_check
    pairs = sample_pairs(sections, candidates, cfg.depends.window, mc.per_group, cfg.seed, mc.min_tokens)

    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "pairs.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for p in sorted(pairs, key=lambda p: p["pair_id"]):
            f.write(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n")
    ordered = sorted(pairs, key=lambda p: p["pair_id"])
    for path in sheets:
        write_sheet(path, ordered, nodes)

    stats = {"created_at": now_utc(), "run_id": cfg.run_id, "source_run_model": cfg.llm.model,
             "note": ("G4 candidates were produced with the dev model above; it only chose which pairs are "
                      "sampled. Labels come from people only; never let an LLM fill the sheet."),
             "seed": cfg.seed, "per_group": mc.per_group, "min_tokens": mc.min_tokens,
             "pairs": len(pairs), "by_group": {g: sum(p["group"] == g for p in pairs) for g in GROUPS},
             "random_same_document": sum(bool(p.get("same_document")) for p in pairs if p["group"] == "random"),
             "sheets": [p.name for p in sheets], "labels_allowed": list(LABELS)}
    write_json(out_dir / "sheet_meta.json", stats)
    return stats

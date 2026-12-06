"""Model check, step 1: the sheets that humans label (docs/pilot_plan.md, "การทดสอบ model 30 คู่").

Batch 1 is 30 pairs (mc-01..30, sheet.csv); batch 2 adds 40 (mc-31..70, batch2_sheet.csv, decision 48).

Pairs (seeded, directed "does A depend on B?"):
- `per_group` from G4 candidates (user -> definer, other document)
- `per_group` from G3 window pairs (same document, <= depends.window apart, either direction)
- `per_group` random ordered pairs of distinct sections (any document)
No pair appears twice. Sections shorter than `min_tokens` are left out: a title-only section gives a labeller
nothing to judge (decision recorded in docs/decisions.md).

Files in model_check/ (pairs.jsonl, sheet.csv, batch2_sheet.csv and sheet_meta.json are committed, decision 49;
the labels are the gold set, so a labelled sheet is never rewritten):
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

from depgraph.config import Config
from depgraph.errors import DepgraphError
from depgraph.infra.jsonl import read_jsonl, write_json
from depgraph.infra.runinfo import now_utc
from depgraph.pipeline.depends import page_title, window_pairs

GROUPS = ("g4_candidate", "g3_window", "random")
QUESTION = (
    "Does A depend on B? If a reader saw only A, without B, would they miss a definition, fact, value or "
    "step that B explains? / ถ้าผู้อ่านเห็นแค่ A โดยไม่มี B จะเข้าใจหรือทำตาม A ได้ไม่ครบหรือไม่"
)
SHEET_COLS = ["pair_id", "a_page", "a_heading", "a_text", "b_page", "b_heading", "b_text", "question", "label", "note"]
LABELS = ("yes", "no", "unsure")


def _group_pools(sections: list[dict], candidates: list[dict], window: int) -> dict[str, list[dict[str, Any]]]:
    """Candidate pools for the two groups the pipeline actually judges (G4 candidates, G3 window pairs)."""
    return {
        "g4_candidate": [
            {
                "source": c["source"],
                "target": c["target"],
                "matched_term": c["matched_term"],
                "match": c["match"],
                "match_score": c["score"],
            }
            for c in candidates
        ],
        "g3_window": [{"source": a, "target": b, "window_distance": d} for a, b, d in window_pairs(sections, window)],
    }


def _take(
    group: str, pool: list[dict[str, Any]], n: int, rng_key: str, ok: set[str], taken: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    pool = sorted(
        (p for p in pool if p["source"] in ok and p["target"] in ok and (p["source"], p["target"]) not in taken),
        key=lambda p: (p["source"], p["target"]),
    )
    got = random.Random(rng_key).sample(pool, min(n, len(pool)))
    for p in got:
        taken.add((p["source"], p["target"]))
    return [{"group": group, **p} for p in got]


def sample_pairs(
    sections: list[dict], candidates: list[dict], window: int, per_group: int, seed: int, min_tokens: int
) -> list[dict[str, Any]]:
    ok = {s["node_id"] for s in sections if s["n_tokens"] >= min_tokens}
    doc_of = {s["node_id"]: s["doc_id"] for s in sections}
    taken: set[tuple[str, str]] = set()
    pools = _group_pools(sections, candidates, window)
    out: list[dict[str, Any]] = []
    for group in ("g4_candidate", "g3_window"):
        out += _take(group, pools[group], per_group, f"{seed}|model_check|{group}", ok, taken)
    ids = sorted(ok)
    rng = random.Random(f"{seed}|model_check|random-pool")
    pool: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    while len(pool) < per_group * 20 and len(ids) > 1 and len(seen) < len(ids) * (len(ids) - 1):
        a, b = rng.sample(ids, 2)
        if (a, b) not in seen:
            seen.add((a, b))
            pool.append({"source": a, "target": b, "same_document": doc_of[a] == doc_of[b]})
    out += _take("random", pool, per_group, f"{seed}|model_check|random", ok, taken)

    rng = random.Random(f"{seed}|model_check|order")
    rng.shuffle(out)
    for i, p in enumerate(out, 1):
        p["pair_id"] = f"mc-{i:02d}"
    return out


def sample_extra(
    sections: list[dict],
    candidates: list[dict],
    window: int,
    extra: dict[str, int],
    seed: int,
    min_tokens: int,
    existing: list[dict[str, Any]],
    batch: int = 2,
) -> list[dict[str, Any]]:
    """More pairs after the first sheet was labelled (decision 48): only the groups in `extra`, never a pair
    already in `existing`, numbered after the highest existing pair_id. Seeded per batch, so the same inputs give
    the same pairs. Each new pair carries `batch`."""
    unknown = sorted(set(extra) - {"g4_candidate", "g3_window"})
    if unknown:
        raise DepgraphError(f"STOP: model_check.extra groups must be g4_candidate / g3_window, not {unknown}")
    ok = {s["node_id"] for s in sections if s["n_tokens"] >= min_tokens}
    taken = {(p["source"], p["target"]) for p in existing}
    pools = _group_pools(sections, candidates, window)
    out: list[dict[str, Any]] = []
    for group in ("g4_candidate", "g3_window"):
        if extra.get(group):
            out += _take(group, pools[group], extra[group], f"{seed}|model_check|batch{batch}|{group}", ok, taken)
    random.Random(f"{seed}|model_check|batch{batch}|order").shuffle(out)
    start = max((int(p["pair_id"].split("-")[1]) for p in existing), default=0)
    for i, p in enumerate(out, start + 1):
        p["pair_id"] = f"mc-{i:02d}"
        p["batch"] = batch
    return out


def _has_labels(path: Path) -> bool:
    if not path.exists():
        return False
    with path.open(encoding="utf-8-sig", newline="") as f:
        return any((r.get("label") or "").strip() for r in csv.DictReader(f))


def later_batches(out_dir: Path) -> list[int]:
    """Batch numbers > 1 already recorded in pairs.jsonl or sheet_meta.json (build_sheet would erase them)."""
    found: set[int] = set()
    pairs_path, meta_path = out_dir / "pairs.jsonl", out_dir / "sheet_meta.json"
    if pairs_path.exists():
        found |= {int(p.get("batch", 1)) for p in read_jsonl(pairs_path)}
    if meta_path.exists():
        found |= {int(b) for b in json.loads(meta_path.read_text(encoding="utf-8")).get("batches", {})}
    return sorted(b for b in found if b > 1)


def write_sheet(path: Path, pairs: list[dict], nodes: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel opens UTF-8 correctly
        w = csv.DictWriter(f, fieldnames=SHEET_COLS)
        w.writeheader()
        for p in pairs:
            a, b = nodes[p["source"]], nodes[p["target"]]
            w.writerow(
                {
                    "pair_id": p["pair_id"],
                    "a_page": page_title(nodes, a["doc_id"]),
                    "a_heading": " > ".join(a["heading_path"]),
                    "a_text": a["text"],
                    "b_page": page_title(nodes, b["doc_id"]),
                    "b_heading": " > ".join(b["heading_path"]),
                    "b_text": b["text"],
                    "question": QUESTION,
                    "label": "",
                    "note": "",
                }
            )


def _require_run_inputs(run: Path) -> None:
    for name in ("nodes.jsonl", "candidates.jsonl"):
        if not (run / name).exists():
            raise DepgraphError(f"STOP: {run / name} not found; run g1 and `g4 --candidates-only` first")


def build_sheet(cfg: Config, out_dir: Path, reviewers: list[str]) -> dict[str, Any]:
    run = cfg.out_dir
    _require_run_inputs(run)
    sheets = [out_dir / "sheet.csv"] + [out_dir / f"sheet_{r}.csv" for r in reviewers]
    labelled = [str(p) for p in sheets if _has_labels(p)]
    if labelled:
        raise DepgraphError(
            f"STOP: these sheets already have labels and would be overwritten: {labelled}. "
            "They are the gold set (in Git, decision 49); do not rebuild them."
        )
    later = later_batches(out_dir)
    if later:
        raise DepgraphError(
            f"STOP: {out_dir} already has batch {later} pairs; rebuilding the first sheet would drop "
            "them from pairs.jsonl and sheet_meta.json."
        )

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

    stats = {
        "created_at": now_utc(),
        "run_id": cfg.run_id,
        "source_run_model": cfg.llm.model,
        "note": (
            "G4 candidates were produced with the dev model above; it only chose which pairs are "
            "sampled. Labels come from people only; never let an LLM fill the sheet."
        ),
        "seed": cfg.seed,
        "per_group": mc.per_group,
        "min_tokens": mc.min_tokens,
        "pairs": len(pairs),
        "by_group": {g: sum(p["group"] == g for p in pairs) for g in GROUPS},
        "random_same_document": sum(bool(p.get("same_document")) for p in pairs if p["group"] == "random"),
        "sheets": [p.name for p in sheets],
        "labels_allowed": list(LABELS),
    }
    write_json(out_dir / "sheet_meta.json", stats)
    return stats


def batch_sheet_name(batch: int) -> str:
    # not "sheet_<x>.csv": that pattern is reserved for per-reviewer copies of the first sheet (kappa)
    return f"batch{batch}_sheet.csv"


def build_extra_sheet(cfg: Config, out_dir: Path, batch: int = 2) -> dict[str, Any]:
    """Append the `model_check.extra` pairs to pairs.jsonl and write them, alone, to batch<N>_sheet.csv.

    The first sheet and its labels are untouched. Re-running gives the same pairs; it refuses once the batch sheet
    has labels."""
    extra = cfg.model_check.extra
    if not extra:
        raise DepgraphError("STOP: model_check.extra is empty in this config")
    pairs_path, sheet = out_dir / "pairs.jsonl", out_dir / batch_sheet_name(batch)
    if not pairs_path.exists():
        raise DepgraphError(f"STOP: {pairs_path} not found; build the first sheet first")
    if _has_labels(sheet):
        raise DepgraphError(
            f"STOP: {sheet} already has labels and would be overwritten. It is part of the gold set "
            "(in Git, decision 49); use a new batch number instead."
        )
    run = cfg.out_dir
    _require_run_inputs(run)

    existing = [p for p in read_jsonl(pairs_path) if p.get("batch", 1) < batch]
    nodes = {n["node_id"]: n for n in read_jsonl(run / "nodes.jsonl")}
    sections = [n for n in nodes.values() if n["node_type"] == "Section"]
    new = sample_extra(
        sections,
        read_jsonl(run / "candidates.jsonl"),
        cfg.depends.window,
        extra,
        cfg.seed,
        cfg.model_check.min_tokens,
        existing,
        batch,
    )
    with pairs_path.open("w", encoding="utf-8", newline="\n") as f:
        for p in sorted(existing + new, key=lambda p: p["pair_id"]):
            f.write(json.dumps(p, ensure_ascii=False, sort_keys=True) + "\n")
    write_sheet(sheet, sorted(new, key=lambda p: p["pair_id"]), nodes)

    meta_path = out_dir / "sheet_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    meta.setdefault("batches", {})[str(batch)] = {
        "created_at": now_utc(),
        "run_id": cfg.run_id,
        "source_run_model": cfg.llm.model,
        "seed": cfg.seed,
        "requested": dict(extra),
        "pairs": len(new),
        "by_group": {g: sum(p["group"] == g for p in new) for g in GROUPS},
        "pair_ids": [new_p["pair_id"] for new_p in sorted(new, key=lambda p: p["pair_id"])],
        "sheet": sheet.name,
        "why": "first sheet had 3 yes out of 30 (all G3); more G3/G4 pairs so precision/recall rest on more positives",
    }
    write_json(meta_path, meta)
    return {
        "batch": batch,
        "new_pairs": len(new),
        "total_pairs": len(existing) + len(new),
        "by_group": meta["batches"][str(batch)]["by_group"],
        "sheet": str(sheet),
    }

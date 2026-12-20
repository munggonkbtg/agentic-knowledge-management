"""Judge check: how well does the DEPENDS judge agree with the people's labels in model_check/ (review plan step 3).

The model-check package was removed by decision 61; this is a small replacement outside src/. It calls the same
`judge()` and prompt that G3 / G4 use, on the labelled sheets in model_check/ (each row carries both texts, so no
corpus is needed), and writes nothing outside --out.

    # score the model in the config (LLM_* from .env apply); a variant per run, repeated with different seeds
    uv run python experiments/judge_check.py run --config config/dev_mac.yaml --repeats 2 --out judge_check/flash
    uv run python experiments/judge_check.py run --config config/dev_mac.yaml --model qwen3.8-27b --thinking on \
        --temperature 0 --repeats 2 --out judge_check/27b-think
    # another prompt version (prompts/<name>.md) with the same judge() and evidence check
    uv run python experiments/judge_check.py run --config config/data.yaml --temperature 0 \
        --prompt depends_counterfactual_v2 --out judge_check/flash-next-v2

    # a new sheet for people to label (batch 3): G3 window pairs and cross-document REFERENCES pairs from a G1 run
    uv run python experiments/judge_check.py sheet --config config/dev_concepts.yaml --n 40

Predicted yes = outcome "edge" (what the pipeline turns into a DEPENDS edge). Rows labelled unsure or not yet
labelled are left out. Labels come from people only: never let an LLM fill a sheet.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from depgraph.core.config import Config, load_config
from depgraph.shared.common import load_nodes, sections_of
from depgraph.shared.depends import PROMPT_NAME, judge, page_title, window_pairs
from depgraph.shared.llm import LLMClient, load_prompt

GOLD = Path(__file__).resolve().parent.parent / "model_check"
COLUMNS = ["pair_id", "a_page", "a_heading", "a_text", "b_page", "b_heading", "b_text", "question", "label", "note"]
MIN_PREDICTED_YES = 10  # fewer judged yes and precision says little: 2/2 has a 95 % interval of 0.34-1.0
QUESTION = (
    "Does A depend on B? If a reader saw only A, without B, would they miss a definition, fact, value or step "
    "that B explains?"
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_gold(gold: Path) -> list[dict[str, Any]]:
    """Labelled rows (yes / no) of every *sheet.csv, with the pair's hidden group and matched term."""
    meta = {p["pair_id"]: p for p in read_jsonl(gold / "pairs.jsonl")}
    rows = []
    for sheet in sorted(gold.glob("*sheet.csv")):
        with sheet.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                label = r["label"].strip().lower()
                if label in ("yes", "no"):
                    rows.append(
                        {**r, "label": label, **{k: meta[r["pair_id"]].get(k) for k in ("group", "matched_term")}}
                    )
    return rows


def sheet_nodes(row: dict[str, Any]) -> dict[str, dict]:
    """The two sections of a sheet row as nodes for judge(): page title and heading path round-trip exactly."""
    nodes: dict[str, dict] = {}
    for side in ("a", "b"):
        doc = f"{side}:doc"
        nodes[doc] = {"heading_path": [row[f"{side}_page"]]}
        nodes[side] = {"doc_id": doc, "heading_path": row[f"{side}_heading"].split(" > "), "text": row[f"{side}_text"]}
    return nodes


def with_llm(cfg: Config, **changes: Any) -> Config:
    changes = {k: v for k, v in changes.items() if v is not None}
    return cfg.model_copy(update={"llm": cfg.llm.model_copy(update=changes)}) if changes else cfg


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """95 % Wilson score interval of k successes in n trials."""
    if not n:
        return None
    p, d = k / n, 1 + z * z / n
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    mid = (p + z * z / (2 * n)) / d
    return [round(mid - half, 3), round(mid + half, 3)]


def score(rows: list[dict[str, Any]], preds: list[list[bool]]) -> dict[str, Any]:
    """precision / recall of repeat 0, and how many pairs changed answer between repeats."""
    tp = sum(p[0] and r["label"] == "yes" for r, p in zip(rows, preds, strict=True))
    fp = sum(p[0] and r["label"] == "no" for r, p in zip(rows, preds, strict=True))
    fn = sum(not p[0] and r["label"] == "yes" for r, p in zip(rows, preds, strict=True))
    return {
        "pairs": len(rows),
        "gold_yes": tp + fn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "precision_ci95": wilson(tp, tp + fp),
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "unstable": sum(len(set(p)) > 1 for p in preds),
    }


def cmd_run(args: argparse.Namespace) -> None:
    think = {"on": True, "off": False}.get(args.thinking or "")
    cfg = with_llm(
        load_config(args.config),
        model=args.model,
        thinking=think,
        temperature=args.temperature,
        reasoning_effort=args.reasoning_effort,
    )
    rows = load_gold(args.gold)
    prompt = load_prompt(cfg.paths.prompts, args.prompt)
    out_rows, preds = [], []
    clients = [LLMClient(cfg.model_copy(update={"seed": cfg.seed + k})) for k in range(args.repeats)]
    try:
        for i, r in enumerate(rows, 1):
            js = [judge(c, prompt, sheet_nodes(r), "a", "b", r["matched_term"]) for c in clients]
            preds.append([j.outcome == "edge" for j in js])
            for k, j in enumerate(js):
                out_rows.append(
                    {"pair_id": r["pair_id"], "repeat": k, "label": r["label"], "group": r["group"], **j.record()}
                )
            print(f"[judge_check] {i}/{len(rows)}", file=sys.stderr, flush=True)
    finally:
        for c in clients:
            c.close()
    by_group = defaultdict(list)
    for r, p in zip(rows, preds, strict=True):
        by_group[r["group"]].append((r, p))
    secs = [x["seconds"] for x in out_rows if x["seconds"] is not None]
    summary = {
        "model": cfg.llm.model,
        "thinking": cfg.llm.thinking,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "temperature": cfg.llm.temperature,
        "repeats": args.repeats,
        "prompt": prompt.version,
        **score(rows, preds),
        "outcomes": dict(Counter(x["outcome"] for x in out_rows)),
        "seconds_per_new_call_mean": round(sum(secs) / len(secs), 2) if secs else None,
        "by_group": {g: score([r for r, _ in v], [p for _, p in v]) for g, v in sorted(by_group.items())},
        "pass": None,
    }
    summary["pass"] = (  # review plan step 3, with enough judged yes to trust the precision
        summary["tp"] + summary["fp"] >= MIN_PREDICTED_YES
        and (summary["precision"] or 0) >= 0.6
        and summary["unstable"] <= 2
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "judgements.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in out_rows), encoding="utf-8"
    )
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


def cmd_sheet(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    nodes = load_nodes(cfg)
    sections = sections_of(nodes)
    seen = {p["pair_id"]: p for p in read_jsonl(args.gold / "pairs.jsonl")}
    done = {frozenset((p["source"], p["target"])) for p in seen.values()}
    long = {s["node_id"] for s in sections if s.get("n_tokens", 0) >= cfg.depends.min_tokens}
    window = [(a, b) for a, b, _ in window_pairs(sections, cfg.depends.window, cfg.depends.min_tokens) if a < b]
    refs = sorted(
        {
            (e["source"], e["target"])
            for e in read_jsonl(cfg.layout.edges_structural)
            if e["edge_type"] == "REFERENCES"
            and e["cross_document"]
            and {e["source"], e["target"]} <= long
            and e["source"].rsplit("#", 1)[-1]
            not in ("whats-next", "heading-whatsnext")  # a "What's next" link list says read on, not needs
        }
    )
    rng = random.Random(args.seed)
    picked: list[tuple[str, str, str]] = []
    for group, pool in (("g3_window", window), ("references", refs)):
        pool = [p for p in pool if frozenset(p) not in done]
        for a, b in rng.sample(pool, min(args.n // 2, len(pool))):
            if group == "g3_window" and rng.random() < 0.5:  # G3 judges both directions
                a, b = b, a
            picked.append((group, a, b))
    rng.shuffle(picked)  # the sheet must not show the group (decision 40)
    batch = 1 + max(p.get("batch", 1) for p in seen.values())
    start = 1 + max(int(k.split("-")[1]) for k in seen)
    sheet = args.gold / f"batch{batch}_sheet.csv"
    if sheet.exists():
        raise SystemExit(f"{sheet} exists: label it, or delete it and its pairs.jsonl rows first")
    new_pairs, sheet_rows = [], []
    for k, (group, a, b) in enumerate(picked, start):
        pid = f"mc-{k:02d}"
        new_pairs.append({"batch": batch, "group": group, "pair_id": pid, "source": a, "target": b})
        sa, sb = nodes[a], nodes[b]
        sheet_rows.append(
            {
                "pair_id": pid,
                "a_page": page_title(nodes, sa["doc_id"]),
                "a_heading": " > ".join(sa["heading_path"]),
                "a_text": sa["text"],
                "b_page": page_title(nodes, sb["doc_id"]),
                "b_heading": " > ".join(sb["heading_path"]),
                "b_text": sb["text"],
                "question": QUESTION,
                "label": "",
                "note": "",
            }
        )
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, COLUMNS)
        w.writeheader()
        w.writerows(sheet_rows)
    with (args.gold / "pairs.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(p, sort_keys=True) + "\n" for p in new_pairs)
    print(f"{sheet}: {len(sheet_rows)} pairs ({dict(Counter(g for g, _, _ in picked))}); label yes / no / unsure")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="judge_check")
    ap.add_argument("--gold", type=Path, default=GOLD, help="folder with *sheet.csv and pairs.jsonl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="judge every labelled pair and score against the labels")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--model")
    run.add_argument("--thinking", choices=["on", "off"])
    run.add_argument("--temperature", type=float)
    run.add_argument("--reasoning-effort", help='e.g. "none": really off on /v1 servers (decision 133)')
    run.add_argument("--prompt", default=PROMPT_NAME, help="prompts/<name>.md, e.g. depends_counterfactual_v2")
    run.add_argument("--repeats", type=int, default=2, help="runs with seed, seed+1, ...: counts unstable answers")
    run.add_argument("--out", type=Path, required=True)
    sh = sub.add_parser("sheet", help="write the next batch of pairs for people to label")
    sh.add_argument("--config", type=Path, required=True, help="a run with G1 output (nodes, REFERENCES)")
    sh.add_argument("--n", type=int, default=40)
    sh.add_argument("--seed", type=int, default=17)
    return ap


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    cmd_run(args) if args.cmd == "run" else cmd_sheet(args)


if __name__ == "__main__":
    main()

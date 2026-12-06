"""Model check, steps 2-3: run each variant on the labelled pairs (mc-01..30 plus batch 2, mc-31..70),
then summarise against the human labels.

Run (one variant at a time, so only one model is in memory):
    depgraph --config config/run.yaml model-check-run --variant A            # repeat 0
    depgraph --config config/run.yaml model-check-run --variant A --repeat 1 # stability runs: 1, 2
For every pair the same counterfactual prompt as G3/G4 is used (G4 pairs get their matched_term, as in G4).
The def-use prompt is also timed on the pairs' A sections, for the G4 time estimate.
Repeat 0 shares the LLM cache with the pipeline; repeats > 0 use seed + repeat and their own cache entries.

Report:
    depgraph --config config/run.yaml model-check-report [--candidates-file PATH]
Gold labels = sheet.csv when it has labels (the consensus file), otherwise the single labelled sheet_<name>.csv;
with two or more labelled reviewer sheets Cohen's kappa is computed between them. Labels from batch<N>_sheet.csv
(extra pairs, decision 48) are added to the gold set. Scores are given overall and per group (G3 window, G4
candidate, random), because the groups are sampled at different rates. Pairs labelled "unsure" or left
empty are not scored. The code only summarises: choosing the model is the researcher's decision.
"""

from __future__ import annotations

import csv
import json
import statistics
import time
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any

from depgraph.config import Config
from depgraph.errors import DepgraphError
from depgraph.infra.jsonl import read_jsonl, write_json
from depgraph.infra.llm import LLMClient, load_prompt
from depgraph.infra.runinfo import now_utc
from depgraph.pipeline.depends import DEF_USE_PROMPT, PROMPT_NAME, judge, page_title, window_pairs

# ---------------------------------------------------------------- run one variant


def run_variant(cfg: Config, name: str, repeat: int = 0) -> dict[str, Any]:
    mc_dir = cfg.paths.model_check
    variants = cfg.model_check.variants
    if name not in variants:
        raise DepgraphError(f"STOP: variant {name!r} not in model_check.variants ({sorted(variants)})")
    vcfg = cfg.with_llm(**variants[name])
    pairs = read_jsonl(mc_dir / "pairs.jsonl")
    nodes = {n["node_id"]: n for n in read_jsonl(cfg.out_dir / "nodes.jsonl")}
    missing = sorted({x for p in pairs for x in (p["source"], p["target"]) if x not in nodes})
    if missing:
        raise DepgraphError(
            f"STOP: {len(missing)} pair sections not in {cfg.out_dir / 'nodes.jsonl'}; run g1 with a "
            "scope that covers concepts/"
        )

    cf_prompt = load_prompt(cfg.paths.prompts, PROMPT_NAME)
    du_prompt = load_prompt(cfg.paths.prompts, DEF_USE_PROMPT)
    client = LLMClient(vcfg)
    rows, du_rows = [], []
    t0 = time.perf_counter()
    try:
        for p in sorted(pairs, key=lambda p: p["pair_id"]):
            j = judge(
                client,
                cf_prompt,
                nodes,
                p["source"],
                p["target"],
                matched_term=p.get("matched_term") if p["group"] == "g4_candidate" else None,
                repeat=repeat,
            )
            rows.append(
                {
                    "pair_id": p["pair_id"],
                    "group": p["group"],
                    "outcome": j.outcome,
                    "answer": j.answer,
                    "evidence_a_found": j.evidence_a_found,
                    "evidence_b_found": j.evidence_b_found,
                    "reason": j.reason,
                    "prompt_tokens": j.prompt_tokens,
                    "completion_tokens": j.completion_tokens,
                    "seconds": j.seconds,
                    "thinking_chars": j.thinking_chars,
                    "done_reason": j.done_reason,
                    "cache_hit": j.cache_hit,
                    "llm_call_id": j.llm_call_id,
                }
            )
        for sid in sorted({p["source"] for p in pairs}):
            s = nodes[sid]
            res = client.call(
                du_prompt,
                repeat=repeat,
                title=page_title(nodes, s["doc_id"]),
                heading=" > ".join(s["heading_path"]),
                text=s["text"],
            )
            p_ = res.parsed
            du_rows.append(
                {
                    "node_id": sid,
                    "parse_ok": isinstance(p_, dict)
                    and isinstance(p_.get("defines"), list)
                    and isinstance(p_.get("uses"), list),
                    "prompt_tokens": res.prompt_tokens,
                    "completion_tokens": res.completion_tokens,
                    "seconds": res.seconds,
                    "thinking_chars": len(res.thinking or ""),
                    "cache_hit": res.cache_hit,
                }
            )
    finally:
        client.close()

    out = mc_dir / "results"
    tag = f"{name}_r{repeat}"
    write_json(
        out / f"{tag}.json",
        {
            "variant": name,
            "repeat": repeat,
            "settings": vcfg.llm.model_dump(),
            "prompts": {"counterfactual": cf_prompt.version, "def_use": du_prompt.version},
            "created_at": now_utc(),
            "wall_seconds": round(time.perf_counter() - t0, 1),
            "pairs": rows,
            "def_use": du_rows,
        },
    )
    return {
        "variant": name,
        "repeat": repeat,
        "pairs": len(rows),
        "def_use_calls": len(du_rows),
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "new_calls": sum(not r["cache_hit"] for r in rows) + sum(not r["cache_hit"] for r in du_rows),
        "file": str(out / f"{tag}.json"),
    }


# ---------------------------------------------------------------- report helpers (pure, unit-tested)


def read_labels(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {r["pair_id"]: (r.get("label") or "").strip().lower() for r in csv.DictReader(f)}


def cohen_kappa(a: dict[str, str], b: dict[str, str]) -> dict[str, Any]:
    keys = sorted(k for k in a if a[k] and b.get(k))
    n = len(keys)
    if n == 0:
        return {"n": 0, "kappa": None}
    agree = sum(a[k] == b[k] for k in keys) / n
    cats = sorted({a[k] for k in keys} | {b[k] for k in keys})
    pe = sum((sum(a[k] == c for k in keys) / n) * (sum(b[k] == c for k in keys) / n) for c in cats)
    kappa = None if pe == 1 else round((agree - pe) / (1 - pe), 4)
    return {"n": n, "observed_agreement": round(agree, 4), "kappa": kappa}


def score(gold: dict[str, str], pred: dict[str, str]) -> dict[str, Any]:
    """pred = pipeline outcome per pair; positive = 'edge' (yes AND both quotes found), as the graph would use."""
    keys = sorted(k for k, v in gold.items() if v in ("yes", "no") and k in pred)
    tp = sum(gold[k] == "yes" and pred[k] == "edge" for k in keys)
    fp = sum(gold[k] == "no" and pred[k] == "edge" for k in keys)
    fn = sum(gold[k] == "yes" and pred[k] != "edge" for k in keys)
    tn = len(keys) - tp - fp - fn
    return {
        "scored": len(keys),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "accuracy": round((tp + tn) / len(keys), 4) if keys else None,
    }


def unstable_pairs(runs: list[dict[str, str]]) -> list[str]:
    """pair_ids whose outcome is not the same in every run."""
    if len(runs) < 2:
        return []
    keys = sorted(set.intersection(*(set(r) for r in runs)))
    return [k for k in keys if len({r[k] for r in runs}) > 1]


def _mean_median(xs: list[float]) -> tuple[float | None, float | None]:
    xs = [x for x in xs if x is not None]
    return (round(statistics.mean(xs), 2), round(statistics.median(xs), 2)) if xs else (None, None)


# ---------------------------------------------------------------- report


def merge_gold(first: dict[str, str], batches: dict[str, dict[str, str]]) -> dict[str, str]:
    """First-sheet labels plus each batch sheet's labels; a pair_id in two sheets is an error."""
    out = dict(first)
    for name, labels in batches.items():
        dup = sorted(set(out) & set(labels))
        if dup:
            raise DepgraphError(f"STOP: {name} repeats pair_ids already labelled: {dup[:5]}")
        out.update(labels)
    return out


def score_by_group(gold: dict[str, str], pred: dict[str, str], group_of: dict[str, str]) -> dict[str, Any]:
    groups = sorted({group_of[k] for k in pred if k in group_of})
    return {g: score({k: v for k, v in gold.items() if group_of.get(k) == g}, pred) for g in groups}


def _gold(mc_dir: Path) -> tuple[dict[str, str], str, dict[str, Any]]:
    first, src, kappas = _gold_first(mc_dir)
    batches = {p.name: read_labels(p) for p in sorted(mc_dir.glob("batch*_sheet.csv"))}
    batches = {k: v for k, v in batches.items() if any(v.values())}
    if batches:
        src = " + ".join([src] + list(batches)) if first else " + ".join(batches)
    return merge_gold(first, batches), src, kappas


def _gold_first(mc_dir: Path) -> tuple[dict[str, str], str, dict[str, Any]]:
    reviewer_sheets = sorted(mc_dir.glob("sheet_*.csv"))
    labelled = {p.stem[len("sheet_") :]: read_labels(p) for p in reviewer_sheets}
    labelled = {k: v for k, v in labelled.items() if any(v.values())}
    kappas = {f"{a} vs {b}": cohen_kappa(labelled[a], labelled[b]) for a, b in combinations(sorted(labelled), 2)}
    main = mc_dir / "sheet.csv"
    if main.exists() and any(read_labels(main).values()):
        return read_labels(main), "sheet.csv", kappas
    if len(labelled) == 1:
        name = next(iter(labelled))
        return labelled[name], f"sheet_{name}.csv", kappas
    if len(labelled) > 1:
        return {}, "none: several reviewer sheets but no consensus in sheet.csv", kappas
    return {}, "none: no labels yet", kappas


REPORT_SETTINGS = ("model", "thinking", "reasoning_effort", "temperature", "top_p", "top_k", "max_tokens")


def _estimate(
    cf_mean: float | None, du_mean: float | None, g3_calls: int, n_sections: int, n_cands: int | None, max_hours: float
) -> dict[str, Any] | None:
    """G3 + G4 hours from measured mean seconds × call counts (an estimate); None when a number is missing."""
    if cf_mean is None or du_mean is None or n_cands is None:
        return None
    g3_h = g3_calls * cf_mean / 3600
    g4_h = (n_sections * du_mean + n_cands * cf_mean) / 3600
    return {
        "g3_hours": round(g3_h, 1),
        "g4_hours": round(g4_h, 1),
        "total_hours": round(g3_h + g4_h, 1),
        "over_limit": g3_h + g4_h > max_hours,
    }


def _variant_summary(
    runs: list[dict[str, Any]],
    gold: dict[str, str],
    group_of: dict[str, str],
    sizes: tuple[int, int, int | None],
    max_hours: float,
) -> dict[str, Any]:
    """Scores, outcome rates, timing and estimate of repeat 0, and stability over all repeats of one variant.

    `sizes` is (g3 calls, sections, G4 candidates or None)."""
    r0 = runs[0]
    pred = {p["pair_id"]: p["outcome"] for p in r0["pairs"]}
    cf_mean, cf_med = _mean_median([p["seconds"] for p in r0["pairs"]])
    du_mean, du_med = _mean_median([d["seconds"] for d in r0["def_use"]])
    n = len(r0["pairs"])
    oc = Counter(pred.values())
    g3_calls, n_sections, n_cands = sizes
    return {
        "settings": {k: r0["settings"].get(k) for k in REPORT_SETTINGS},
        "score": score(gold, pred) if gold else None,
        "score_by_group": score_by_group(gold, pred, group_of) if gold else None,
        "outcomes": dict(oc),
        "parse_error_rate": round(oc["parse_error"] / n, 4) if n else None,
        "evidence_missing_rate": round(oc["yes_evidence_missing"] / n, 4) if n else None,
        "counterfactual_seconds_mean_median": [cf_mean, cf_med],
        "def_use_seconds_mean_median": [du_mean, du_med],
        "prompt_tokens_mean": round(statistics.mean(p["prompt_tokens"] or 0 for p in r0["pairs"])),
        "completion_tokens_mean": round(statistics.mean(p["completion_tokens"] or 0 for p in r0["pairs"])),
        "thinking_chars_mean": round(statistics.mean(p["thinking_chars"] for p in r0["pairs"])),
        "answers_cut_by_max_tokens": sum(p["done_reason"] == "length" for p in r0["pairs"]),
        "repeats": [r["repeat"] for r in runs],
        "unstable_pairs": unstable_pairs([{p["pair_id"]: p["outcome"] for p in r["pairs"]} for r in runs]),
        "estimate": _estimate(cf_mean, du_mean, g3_calls, n_sections, n_cands, max_hours),
    }


def build_report(cfg: Config, candidates_file: Path | None) -> dict[str, Any]:
    mc = cfg.model_check
    mc_dir = cfg.paths.model_check
    res_dir = mc_dir / "results"
    results = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(res_dir.glob("*_r*.json"))}
    if not results:
        raise DepgraphError(f"STOP: no results in {res_dir}; run model-check-run first")
    gold, gold_src, kappas = _gold(mc_dir)
    gold_counts = Counter(v or "empty" for v in gold.values())
    group_of = {p["pair_id"]: p["group"] for p in read_jsonl(mc_dir / "pairs.jsonl")}
    gold_by_group = {
        g: dict(Counter(v or "empty" for k, v in gold.items() if group_of.get(k) == g))
        for g in sorted(set(group_of.values()))
    }

    # pipeline sizes for the time estimate (counted from this config's files)
    nodes = read_jsonl(cfg.out_dir / "nodes.jsonl")
    sections = [n for n in nodes if n["node_type"] == "Section"]
    g3_calls = len(window_pairs(sections, cfg.depends.window))
    cand_path = candidates_file or (cfg.out_dir / "candidates.jsonl")
    n_cands = sum(1 for _ in cand_path.open(encoding="utf-8")) if cand_path.exists() else None

    variants: dict[str, Any] = {}
    for name in sorted({r["variant"] for r in results.values()}):
        runs = sorted((r for r in results.values() if r["variant"] == name), key=lambda r: r["repeat"])
        variants[name] = _variant_summary(runs, gold, group_of, (g3_calls, len(sections), n_cands), mc.max_hours)

    precisions = [
        v["score"]["precision"] for v in variants.values() if v["score"] and v["score"]["precision"] is not None
    ]
    report = {
        "created_at": now_utc(),
        "run_id": cfg.run_id,
        "gold": {"source": gold_src, "counts": dict(gold_counts), "by_group": gold_by_group},
        "kappa": kappas,
        "pipeline_sizes": {
            "sections": len(sections),
            "g3_directed_calls": g3_calls,
            "g4_def_use_calls": len(sections),
            "g4_candidates": n_cands,
            "candidates_file": str(cand_path),
        },
        "variants": variants,
        "stop_rules": {
            "all_precision_below": mc.min_precision,
            "all_below": (bool(precisions) and all(p < mc.min_precision for p in precisions)) if gold else None,
            "max_hours": mc.max_hours,
            "variants_over_time_limit": sorted(
                k for k, v in variants.items() if v["estimate"] and v["estimate"]["over_limit"]
            ),
        },
    }
    write_json(mc_dir / "report.json", report)
    (mc_dir / "report.md").write_text(render_md(report), encoding="utf-8", newline="\n")
    return report


def _f(x: Any) -> str:
    return "–" if x is None else (f"{x:.2f}" if isinstance(x, float) else str(x))


def _md_intro(r: dict[str, Any]) -> list[str]:
    L = [
        f"# Model check report ({r['run_id']})",
        "",
        f"Generated {r['created_at']} by `depgraph model-check-report`. The code only summarises the numbers; "
        "choosing the model and thinking mode is the researcher's decision.",
        "",
        "**Measured**: answers, scores, seconds and tokens on the labelled pairs. **Estimated**: G3 + G4 hours "
        "(measured mean seconds × call counts from this run's files).",
        "",
        f"Gold labels: {r['gold']['source']} — {r['gold']['counts']}. Pairs labelled `unsure` or empty are not scored. "
        "Positive = the pipeline would create the edge (`yes` and both quotes found).",
        "",
    ]
    if r["kappa"]:
        L += [
            "Cohen's kappa between reviewers: "
            + "; ".join(
                f"{k}: κ = {_f(v.get('kappa'))} (n = {v['n']}, agreement {_f(v.get('observed_agreement'))})"
                for k, v in r["kappa"].items()
            ),
            "",
        ]
    return L


def _md_quality(r: dict[str, Any]) -> list[str]:
    L = [
        "## Quality and cost (repeat 0)",
        "",
        "| variant | model | thinking | precision | recall | accuracy | scored | parse err | evidence missing "
        "| s/pair mean (median) | def-use s mean | tokens in/out | cut by max_tokens |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for k, v in r["variants"].items():
        s, st = v["score"] or {}, v["settings"]
        think = f"on ({st['reasoning_effort']})" if st["thinking"] else "off"
        L.append(
            f"| {k} | `{st['model']}` | {think} | {_f(s.get('precision'))} | {_f(s.get('recall'))} | "
            f"{_f(s.get('accuracy'))} | {_f(s.get('scored'))} | {_f(v['parse_error_rate'])} | "
            f"{_f(v['evidence_missing_rate'])} | {_f(v['counterfactual_seconds_mean_median'][0])} "
            f"({_f(v['counterfactual_seconds_mean_median'][1])}) | {_f(v['def_use_seconds_mean_median'][0])} | "
            f"{v['prompt_tokens_mean']}/{v['completion_tokens_mean']} | {v['answers_cut_by_max_tokens']} |"
        )
    return L


def _md_groups(r: dict[str, Any]) -> list[str]:
    L = [
        "",
        "## Precision / recall per group (repeat 0)",
        "",
        "Groups are sampled at different rates, so the overall row is not a corpus-wide rate. The pipeline judges "
        "only G3 window pairs and G4 candidates; random pairs show how often it links unrelated sections.",
        "",
        "Gold per group: " + "; ".join(f"{g}: {c}" for g, c in r["gold"].get("by_group", {}).items()),
        "",
        "| variant | group | scored | tp | fp | fn | precision | recall |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for k, v in r["variants"].items():
        for g, s in (v.get("score_by_group") or {}).items():
            L.append(
                f"| {k} | {g} | {s['scored']} | {s['tp']} | {s['fp']} | {s['fn']} | {_f(s['precision'])} | "
                f"{_f(s['recall'])} |"
            )
    return L


def _md_estimate(r: dict[str, Any]) -> list[str]:
    ps = r["pipeline_sizes"]
    L = [
        "",
        "## Estimated G3 + G4 time (estimate, not measured)",
        "",
        f"Counts: {ps['g3_directed_calls']} G3 calls, {ps['g4_def_use_calls']} def-use calls, "
        f"{_f(ps['g4_candidates'])} G4 candidates (`{ps['candidates_file']}`).",
        "",
        "| variant | G3 h | G4 h | total h | over limit |",
        "| --- | --- | --- | --- | --- |",
    ]
    for k, v in r["variants"].items():
        e = v["estimate"] or {}
        L.append(
            f"| {k} | {_f(e.get('g3_hours'))} | {_f(e.get('g4_hours'))} | {_f(e.get('total_hours'))} | "
            f"{_f(e.get('over_limit'))} |"
        )
    return L


def _md_stability_and_stop_rules(r: dict[str, Any]) -> list[str]:
    L = ["", "## Stability", "", "| variant | repeats | pairs whose outcome changed |", "| --- | --- | --- |"]
    for k, v in r["variants"].items():
        L.append(f"| {k} | {v['repeats']} | {len(v['unstable_pairs'])} {v['unstable_pairs'] or ''} |")
    sr = r["stop_rules"]
    L += [
        "",
        "## Plan stop rules",
        "",
        f"- Every variant precision < {sr['all_precision_below']}: **{_f(sr['all_below'])}**"
        + (" (no labels yet)" if sr["all_below"] is None else ""),
        f"- Estimated G3 + G4 > {sr['max_hours']} h: **{', '.join(sr['variants_over_time_limit']) or 'none'}**",
        "",
    ]
    return L


def render_md(r: dict[str, Any]) -> str:
    L = _md_intro(r) + _md_quality(r) + _md_groups(r) + _md_estimate(r) + _md_stability_and_stop_rules(r)
    return "\n".join(L)

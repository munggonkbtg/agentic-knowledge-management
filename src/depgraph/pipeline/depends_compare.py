"""`depgraph depends-compare`: the grouped DEPENDS judge measured against per-pair judgements that already exist.

An experiment, not a stage: nothing reads its output. It picks section A of the run whose window pairs (with the
run's window, min_tokens and skip_headings) were all judged in a per-pair judgements file
(depends_within_judgements.jsonl format), half of them with at least one per-pair edge and half with none, sampled
with a seed. Each A's group(s) are asked with `judge_group` twice: B sections in document order and reversed. No
re-asking: this measures the grouped judge alone.

Report: per-pair edges the grouped judge recovers (rate, 95 % Wilson interval), edges it adds, Cohen's kappa between
grouped and per-pair outcomes and between the two orders, rates of parse_error, yes_evidence_missing, unsure and cut
answers, the same split by group size and by B before / after A, tokens and calls; plus every disagreement as JSONL.
Pass: at least 95 % of per-pair edges recovered in both orders, kappa between the orders at least 0.8, no answer cut
at max_tokens. `--dry-run` prints the planned calls and an estimate of the tokens, and sends nothing.
"""

from __future__ import annotations

import math
import random
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from depgraph.clients.llm import LLMClient, in_order, load_prompt
from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError
from depgraph.core.files import read_jsonl, write_json, write_jsonl
from depgraph.pipeline.common import load_nodes, progress, sections_of
from depgraph.pipeline.depends import (
    Judgement,
    b_block,
    call_usage,
    group_pairs,
    judge_group,
    usage_stats,
    window_pairs,
)

ORDERS = ("document", "reversed")
PASS_RECOVERED = 0.95
PASS_ORDER_KAPPA = 0.8


# ---------------------------------------------------------------- statistics


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson score interval of k successes in n; None when n is 0."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(c - h, 4), round(c + h, 4)


def cohen_kappa(x: Sequence[str], y: Sequence[str]) -> float | None:
    """Cohen's kappa of two label sequences of equal length; None when empty. 1.0 when both use one same label."""
    n = len(x)
    if n == 0:
        return None
    po = sum(a == b for a, b in zip(x, y, strict=True)) / n
    cx, cy = Counter(x), Counter(y)
    pe = sum(cx[c] * cy[c] for c in cx) / (n * n)
    return 1.0 if pe == 1 else round((po - pe) / (1 - pe), 4)


# ---------------------------------------------------------------- selection


def select(
    cfg: Config, nodes: dict[str, dict], per_pair: dict[str, dict], per_half: int, seed: int
) -> tuple[dict[str, list[str]], dict[str, Any]]:
    """{A: its B sections} for the sampled A sections, and how many were eligible / sampled per half."""
    pairs = window_pairs(sections_of(nodes), cfg.depends.window, cfg.depends.min_tokens, cfg.depends.skip_headings)
    bs_of: dict[str, list[str]] = defaultdict(list)
    for a, b, _ in pairs:
        bs_of[a].append(b)
    eligible = sorted(a for a, bs in bs_of.items() if all(f"{a}=>{b}" in per_pair for b in bs))
    with_edge = [a for a in eligible if any(per_pair[f"{a}=>{b}"]["outcome"] == "edge" for b in bs_of[a])]
    has_edge = set(with_edge)
    without = [a for a in eligible if a not in has_edge]
    rng = random.Random(seed)
    picked = rng.sample(with_edge, min(per_half, len(with_edge))) + rng.sample(without, min(per_half, len(without)))
    info = {
        "eligible_with_edge": len(with_edge),
        "eligible_without_edge": len(without),
        "sampled_with_edge": min(per_half, len(with_edge)),
        "sampled_without_edge": min(per_half, len(without)),
    }
    return {a: bs_of[a] for a in picked}, info


def plan_groups(
    nodes: dict[str, dict], sample: dict[str, list[str]], max_group_tokens: int
) -> list[tuple[str, list[str]]]:
    """Every (A, Bs) call of the experiment: the groups of grouped mode, each in document order and reversed."""
    groups = group_pairs([(a, b) for a, bs in sample.items() for b in bs], nodes, max_group_tokens)
    return [(a, bs) for a, bs in groups] + [(a, bs[::-1]) for a, bs in groups]


# ---------------------------------------------------------------- the report


def _outcomes(js: list[Judgement], per_pair: dict[str, dict]) -> dict[str, Any]:
    pp = [per_pair[f"{j.source}=>{j.target}"]["outcome"] for j in js]
    gr = [j.outcome for j in js]
    edges = sum(o == "edge" for o in pp)
    recovered = sum(p == "edge" and g == "edge" for p, g in zip(pp, gr, strict=True))
    n = len(js)
    return {
        "pairs": n,
        "per_pair_edges": edges,
        "recovered": recovered,
        "recovered_rate": round(recovered / edges, 4) if edges else None,
        "recovered_rate_95ci": wilson(recovered, edges),
        "extra_edges": sum(p != "edge" and g == "edge" for p, g in zip(pp, gr, strict=True)),
        "kappa_with_per_pair": cohen_kappa(gr, pp),
        "outcomes": dict(Counter(gr)),
        **{
            f"{o}_rate": round(gr.count(o) / n, 4) if n else None
            for o in ("parse_error", "yes_evidence_missing", "unsure")
        },
    }


def report(
    nodes: dict[str, dict], per_pair: dict[str, dict], by_order: dict[str, list[list[Judgement]]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The report and the disagreements, from the judgements of every call in both orders."""
    out: dict[str, Any] = {"orders": {}}
    flat = {o: {(j.source, j.target): j for c in calls for j in c} for o, calls in by_order.items()}
    for order, calls in by_order.items():
        js = [j for c in calls for j in c]

        def split(key: Any, js: list[Judgement] = js) -> dict[str, Any]:
            parts: dict[str, list[Judgement]] = defaultdict(list)
            for j in js:
                parts[str(key(j))].append(j)
            return {k: _outcomes(v, per_pair) for k, v in sorted(parts.items())}

        def position(j: Judgement) -> str:
            return "b_before_a" if nodes[j.target].get("order", 0) < nodes[j.source].get("order", 0) else "b_after_a"

        out["orders"][order] = {
            **_outcomes(js, per_pair),
            "calls_truncated": sum(c[0].done_reason == "length" for c in calls if c),
            "by_group_size": split(lambda j: j.extra["group_size"]),
            "by_position": split(position),
            "usage": usage_stats([call_usage(c) for c in calls if c]),
        }
    keys = sorted(flat[ORDERS[0]])
    out["kappa_between_orders"] = cohen_kappa([flat[ORDERS[0]][k].outcome for k in keys],
                                              [flat[ORDERS[1]][k].outcome for k in keys])  # fmt: skip
    rec = [out["orders"][o]["recovered_rate"] for o in ORDERS]
    truncated = sum(out["orders"][o]["calls_truncated"] for o in ORDERS)
    out["pass"] = {
        f"recovered_rate >= {PASS_RECOVERED} in both orders": {
            "value": rec,
            "holds": all(r is not None and r >= PASS_RECOVERED for r in rec),
        },
        f"kappa_between_orders >= {PASS_ORDER_KAPPA}": {
            "value": out["kappa_between_orders"],
            "holds": out["kappa_between_orders"] is not None and out["kappa_between_orders"] >= PASS_ORDER_KAPPA,
        },
        "no answer cut at max_tokens": {"value": truncated, "holds": truncated == 0},
    }
    out["passed"] = all(c["holds"] for c in out["pass"].values())
    disagreements = []
    for k in keys:
        pp = per_pair[f"{k[0]}=>{k[1]}"]
        got = {o: flat[o][k] for o in ORDERS}
        if any(j.outcome != pp["outcome"] for j in got.values()):
            disagreements.append({
                "pair_id": f"{k[0]}=>{k[1]}",
                "per_pair": {f: pp.get(f) for f in ("outcome", "reason", "evidence_a", "evidence_b")},
                **{o: {"outcome": j.outcome, "reason": j.reason, "evidence_a": j.evidence_a, "evidence_b": j.evidence_b,
                       "group_size": j.extra["group_size"], "label": j.extra["group_label"]} for o, j in got.items()},
            })  # fmt: skip
    return out, disagreements


# ---------------------------------------------------------------- dry run


def estimate(
    cfg: Config, nodes: dict[str, dict], calls: list[tuple[str, list[str]]], per_pair: dict[str, dict]
) -> dict[str, Any]:
    """Planned calls and estimated tokens, without any request: the grouped prompt's fixed text and each B's label
    lines counted with the embedding tokenizer (as `n_tokens`), plus the sections' `n_tokens`; answer tokens from the
    per-pair answers' mean completion tokens times the group size, and the calls whose estimated answer exceeds
    `depends.grouped_max_tokens` (they would be cut, every B a parse error)."""
    from depgraph.clients.embedding import embedding_token_count

    prompt = load_prompt(cfg.paths.prompts, cfg.depends.grouped_prompt)
    fixed_text = prompt.system + "\n" + prompt.user.safe_substitute(title_a="", heading_a="", text_a="", b_blocks="",
                                                                    n_b="9", b_labels="B1, B2")  # fmt: skip
    fixed = embedding_token_count(cfg.embedding, fixed_text, raw=True)
    blank = {"x": {"node_id": "x", "doc_id": "x", "heading_path": [""], "text": ""}, **nodes}
    per_b = embedding_token_count(cfg.embedding, b_block("B1", blank, "x", None), raw=True)

    def n_tokens(node_id: str) -> int:
        return int(nodes[node_id].get("n_tokens") or 0)

    prompt_tokens = sum(fixed + n_tokens(a) + sum(n_tokens(b) + per_b for b in bs) for a, bs in calls)
    done = [r["completion_tokens"] for r in per_pair.values() if isinstance(r.get("completion_tokens"), int)]
    mean_answer = sum(done) / len(done) if done else None
    per_minute = cfg.llm.max_requests_per_minute
    return {
        "calls": len(calls),
        "pairs_judged_per_order": sum(len(bs) for _, bs in calls) // 2,
        "estimated": "tokens are estimates, not counts: no request is sent in a dry run",
        "prompt_tokens_estimate": prompt_tokens,
        "prompt_tokens_fixed_per_call_estimate": fixed,
        "answer_tokens_estimate": round(mean_answer * sum(len(bs) for _, bs in calls)) if mean_answer else None,
        "answer_token_budget": len(calls) * cfg.depends.grouped_max_tokens,
        "calls_answer_over_budget_estimate": (
            sum(mean_answer * len(bs) > cfg.depends.grouped_max_tokens for _, bs in calls) if mean_answer else None
        ),
        "minutes_at_max_requests_per_minute": round(len(calls) / per_minute, 1) if per_minute else None,
    }


# ---------------------------------------------------------------- command


def run_compare(
    cfg: Config,
    judgements: Path,
    per_half: int = 150,
    seed: int | None = None,
    out: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not judgements.is_file():
        raise DepgraphError(f"STOP: per-pair judgements file {judgements} not found")
    nodes = load_nodes(cfg)
    per_pair = {r["pair_id"]: r for r in read_jsonl(judgements)}
    seed = cfg.seed if seed is None else seed
    sample, info = select(cfg, nodes, per_pair, per_half, seed)
    calls = plan_groups(nodes, sample, cfg.depends.max_group_tokens)
    head = {
        "judgements": str(judgements),
        "seed": seed,
        "per_half": per_half,
        "sample": info,
        "max_group_tokens": cfg.depends.max_group_tokens,
        "grouped_max_tokens": cfg.depends.grouped_max_tokens,
    }
    if dry_run:
        return {**head, "dry_run": True, **estimate(cfg, nodes, calls, per_pair)}

    prompt = load_prompt(cfg.paths.prompts, cfg.depends.grouped_prompt)
    half = len(calls) // 2
    with LLMClient(cfg) as base:
        client = base.with_max_tokens(cfg.depends.grouped_max_tokens)
        results = []
        t0 = time.perf_counter()
        for k, js in enumerate(in_order(lambda c: judge_group(client, prompt, nodes, c[0], c[1]), calls, 0,
                                        cfg.llm.concurrency), 1):  # fmt: skip
            results.append(js)
            progress("depends-compare", k, len(calls), t0)
    by_order = {ORDERS[0]: results[:half], ORDERS[1]: results[half:]}
    rep, disagreements = report(nodes, per_pair, by_order)
    folder = out or cfg.layout.depends_compare
    rep = {**head, "model": cfg.llm.model, "prompt": prompt.version, **rep}
    write_json(folder / "report.json", rep)
    write_jsonl(folder / "disagreements.jsonl", disagreements, None, "pair_id")
    return rep

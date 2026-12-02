"""G3: DEPENDS within a document.

Pairs: sections of one document, ordered by `order`, at most `depends.window` positions apart.
Each pair is asked in both directions ("A depends on B?" and "B depends on A?") as separate calls.
An edge is kept only when the answer is yes AND both quotes are found in the section texts by code.

Outputs (output/<run_id>/): edges_depends_within.jsonl, depends_within_unsure.jsonl,
depends_within_judgements.jsonl (every call), stats/g3_depends_within.json, runs/<run_id>/stats_g3.json.
Stops with exit code 3 when the plan's stop rule fires after the first `depends.stop_check_calls` calls.
"""

from __future__ import annotations

import sys
import time
from collections import defaultdict
from typing import Any

from depgraph.config import Config
from depgraph.core.schemas import Edge, edge_id
from depgraph.infra.jsonl import read_jsonl, write_json, write_jsonl
from depgraph.infra.llm import LLMClient, load_prompt
from depgraph.infra.runinfo import now_utc, record_stage
from depgraph.pipeline.depends import PROMPT_NAME, Judgement, call_stats, failure_rates, judge


class StopRule(SystemExit):
    pass


def window_pairs(sections: list[dict], window: int) -> list[tuple[str, str, int]]:
    """Directed (A, B, distance) pairs: both directions of every within-document pair at most `window` apart."""
    by_doc: dict[str, list[dict]] = defaultdict(list)
    for s in sections:
        by_doc[s["doc_id"]].append(s)
    out = []
    for doc in sorted(by_doc):
        secs = sorted(by_doc[doc], key=lambda s: (s["order"], s["node_id"]))
        for i in range(len(secs)):
            for j in range(i + 1, min(len(secs), i + window + 1)):
                a, b = secs[i]["node_id"], secs[j]["node_id"]
                out += [(a, b, j - i), (b, a, j - i)]
    return out


def check_stop(js: list[Judgement], cfg: Config) -> dict[str, Any] | None:
    n = cfg.depends.stop_check_calls
    if len(js) != n:
        return None
    r = failure_rates(js)
    lim = cfg.depends.stop_max_rate
    if r["parse_error_rate"] > lim or r["evidence_missing_rate"] > lim:
        return {"after_calls": n, "limit": lim, **r}
    return None


def to_edge(j: Judgement, run_id: str, distance: int) -> Edge:
    return Edge(
        edge_id=edge_id("DEPENDS", j.source, j.target),
        edge_type="DEPENDS",
        source=j.source,
        target=j.target,
        cross_document=False,
        directed=True,
        method="window+counterfactual",
        run_id=run_id,
        attrs={
            "evidence_source": j.evidence_a,
            "evidence_target": j.evidence_b,
            "reason": j.reason,
            "llm_call_id": j.llm_call_id,
            "window_distance": distance,
            "prompt": PROMPT_NAME,
        },
    )


def run_g3(cfg: Config) -> dict[str, Any]:
    out = cfg.out_dir
    if not (out / "nodes.jsonl").exists():
        raise SystemExit("STOP: nodes.jsonl not found; run g1 first")
    nodes = {n["node_id"]: n for n in read_jsonl(out / "nodes.jsonl")}
    sections = [n for n in nodes.values() if n["node_type"] == "Section"]
    pairs = window_pairs(sections, cfg.depends.window)
    prompt = load_prompt(cfg.paths.prompts, PROMPT_NAME)
    client = LLMClient(cfg)

    js: list[Judgement] = []
    dist: dict[tuple[str, str], int] = {}
    stopped: dict[str, Any] | None = None
    t0 = time.perf_counter()
    try:
        for k, (a, b, d) in enumerate(pairs, 1):
            j = judge(client, prompt, nodes, a, b)
            js.append(j)
            dist[(a, b)] = d
            if k % 25 == 0 or k == len(pairs):
                print(
                    f"[g3] {k}/{len(pairs)} calls, {sum(x.outcome == 'edge' for x in js)} edges, "
                    f"{time.perf_counter() - t0:.0f}s",
                    file=sys.stderr,
                    flush=True,
                )
            stopped = check_stop(js, cfg)
            if stopped:
                break
    finally:
        client.close()

    edges = [to_edge(j, cfg.run_id, dist[(j.source, j.target)]) for j in js if j.outcome == "edge"]
    unsure = [j.record() | {"window_distance": dist[(j.source, j.target)]} for j in js if j.outcome == "unsure"]
    judgements = [
        j.record() | {"window_distance": dist[(j.source, j.target)], "pair_id": f"{j.source}=>{j.target}"} for j in js
    ]
    write_jsonl(out / "edges_depends_within.jsonl", edges, Edge, "edge_id")
    for r in unsure:
        r["pair_id"] = f"{r['source']}=>{r['target']}"
    write_jsonl(out / "depends_within_unsure.jsonl", unsure, None, "pair_id")
    write_jsonl(out / "depends_within_judgements.jsonl", judgements, None, "pair_id")

    n_sec = len(sections)
    stats = {
        "stage": "G3",
        "run_id": cfg.run_id,
        "created_at": now_utc(),
        "measured": "all values are counted from this run; nothing is estimated",
        "model": cfg.llm.model,
        "thinking": cfg.llm.thinking,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "prompt": prompt.version,
        "window": cfg.depends.window,
        "sections": n_sec,
        "directed_pairs_planned": len(pairs),
        "directed_pairs_checked": len(js),
        "edges": len(edges),
        "edges_per_section": round(len(edges) / n_sec, 3) if n_sec else 0.0,
        "edges_by_distance": {
            str(d): sum(1 for e in edges if e.attrs["window_distance"] == d) for d in range(1, cfg.depends.window + 1)
        },
        "unsure": len(unsure),
        "wall_seconds": round(time.perf_counter() - t0, 1),
        **call_stats(js),
        "stop_rule": {
            "checked_after": cfg.depends.stop_check_calls,
            "limit": cfg.depends.stop_max_rate,
            "first_calls": failure_rates(js[: cfg.depends.stop_check_calls]),
            "stopped": stopped,
        },
    }
    write_json(out / "stats" / "g3_depends_within.json", stats)
    write_json(cfg.run_dir / "stats_g3.json", stats)
    record_stage(cfg, "g3", {"edges": len(edges), "calls": len(js), "stopped": bool(stopped)})
    if stopped:
        raise StopRule(3)
    return stats

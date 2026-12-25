"""G3: DEPENDS within a document.

Pairs: sections of one document, ordered by `order`, at most `depends.window` positions apart; a section and its
own ancestor, sections under `depends.min_tokens` and sections whose heading is in `depends.skip_headings` are not
paired.
Each pair is asked in both directions ("A depends on B?" and "B depends on A?") as separate calls
(`depends.mode: pair`, the reference method). `depends.mode: grouped` (experimental: not yet shown to give the same
edges; `depgraph depends-compare` measures that) asks once per section A with all its pairs' B sections, then re-asks
unclear answers pair by pair (`depends.run_grouped`).
An edge is kept only when the answer is yes AND both quotes are found in the section texts by code.

Outputs (output/<run_id>/): edges_depends_within.jsonl, depends_within_unsure.jsonl,
depends_within_judgements.jsonl (every call), stats/g3_depends_within.json, runs/<run_id>/stats_g3.json; all written
only when the step ends. While it runs, every judgement is appended to depends_within_judgements.partial.jsonl
(flushed every 50), which is removed once the files above are written and left behind by a stop or a crash.
Stops with exit code 3 when the plan's stop rule fires after the first `depends.stop_check_calls` calls (or after
all calls when there are fewer).
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

from depgraph.clients.llm import LLMClient, in_order, load_prompt
from depgraph.core.config import Config
from depgraph.core.errors import StopRuleError
from depgraph.core.files import sha256_by_name, write_jsonl
from depgraph.core.runrecord import record_stage
from depgraph.graph.schemas import Edge, edge_id
from depgraph.pipeline.common import (
    MEASURED_RUN,
    keep_inputs_record,
    load_nodes,
    progress,
    sections_of,
    stats_header,
    write_stage_stats,
)
from depgraph.pipeline.depends import (
    STOP_MESSAGE,
    Judgement,
    PartialFile,
    answered_by_group,
    call_stats,
    failure_rates,
    group_pairs,
    judge,
    run_grouped,
    stop_check_at,
    stop_rule_hit,
    whole_run_hit,
    window_pairs,
)


def to_edge(j: Judgement, run_id: str, distance: int, prompt: str, grouped_prompt: str | None = None) -> Edge:
    """An edge from a "yes" with both quotes found; `method` and `prompt` name the judge that gave it: the per-pair
    judge (`window+counterfactual`) or a grouped answer (`window+grouped-counterfactual`, the grouped prompt)."""
    grouped = answered_by_group(j)
    return Edge(
        edge_id=edge_id("DEPENDS", j.source, j.target),
        edge_type="DEPENDS",
        source=j.source,
        target=j.target,
        cross_document=False,
        directed=True,
        method="window+grouped-counterfactual" if grouped else "window+counterfactual",
        run_id=run_id,
        attrs={
            "evidence_source": j.evidence_a,
            "evidence_target": j.evidence_b,
            "reason": j.reason,
            "llm_call_id": j.llm_call_id,
            "window_distance": distance,
            "prompt": grouped_prompt if grouped and grouped_prompt else prompt,
        },
    )


def judgement_record(j: Judgement, dist: dict[tuple[str, str], int]) -> dict[str, Any]:
    """One line of depends_within_judgements.jsonl (and of the partial file G3 appends while it runs)."""
    return j.record() | {"window_distance": dist[(j.source, j.target)], "pair_id": f"{j.source}=>{j.target}"}


def run_g3(cfg: Config) -> dict[str, Any]:
    lay = cfg.layout
    read = sha256_by_name(lay.root, [lay.nodes])
    nodes = load_nodes(cfg)
    sections = sections_of(nodes)
    skipped: Counter[str] = Counter()
    pairs = window_pairs(sections, cfg.depends.window, cfg.depends.min_tokens, cfg.depends.skip_headings, skipped)
    prompt = load_prompt(cfg.paths.prompts, cfg.depends.prompt)

    js: list[Judgement] = []
    dist = {(a, b): d for a, b, d in pairs}
    stopped: dict[str, Any] | None = None
    check_at = stop_check_at(len(pairs), cfg)
    t0 = time.perf_counter()
    lay.running("g3").parent.mkdir(parents=True, exist_ok=True)
    lay.running("g3").write_text("", encoding="utf-8")
    grouped = cfg.depends.mode == "grouped"
    mode_stats: dict[str, Any] = {"mode": cfg.depends.mode}
    with LLMClient(cfg) as client, PartialFile(lay.depends_within_partial) as partial:
        if grouped:
            groups = group_pairs(pairs, nodes, cfg.depends.max_group_tokens)
            js, stopped, mode_stats = run_grouped(
                cfg,
                client,
                nodes,
                groups,
                prompt,
                on_judgement=lambda j: partial.add(judgement_record(j, dist)),
                tag="g3",
            )
        else:
            answers = in_order(lambda p: judge(client, prompt, nodes, p[0], p[1]), pairs, check_at, cfg.llm.concurrency)
            for k, j in enumerate(answers, 1):
                js.append(j)
                partial.add(judgement_record(j, dist))
                progress("g3", k, len(pairs), t0, f"{sum(x.outcome == 'edge' for x in js)} edges, ")
                if k == check_at:
                    stopped = stop_rule_hit(failure_rates(js), cfg, check_at)
                    if stopped:
                        break
            stopped = stopped or whole_run_hit(failure_rates(js), cfg, len(js), check_at)

    edges = [
        to_edge(j, cfg.run_id, dist[(j.source, j.target)], cfg.depends.prompt, cfg.depends.grouped_prompt)
        for j in js
        if j.outcome == "edge"
    ]
    unsure = [j.record() | {"window_distance": dist[(j.source, j.target)]} for j in js if j.outcome == "unsure"]
    judgements = [judgement_record(j, dist) for j in js]
    if not stopped:  # a stopped step keeps the previous files (QA-016): G5 must not load half a round
        write_jsonl(lay.edges_depends_within, edges, Edge, "edge_id")
        for r in unsure:
            r["pair_id"] = f"{r['source']}=>{r['target']}"
        write_jsonl(lay.depends_within_unsure, unsure, None, "pair_id")
        write_jsonl(lay.depends_within_judgements, judgements, None, "pair_id")
        lay.depends_within_partial.unlink(missing_ok=True)  # the final files hold every judgement now

    usage = mode_stats.pop("usage_all_calls", None)  # grouped: counts LLM calls, not judgements
    n_sec = len(sections)
    stats = {
        **stats_header(cfg, "G3", MEASURED_RUN),
        "model": cfg.llm.model,
        "thinking": cfg.llm.thinking,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "prompt": prompt.version,
        "window": cfg.depends.window,
        "min_tokens": cfg.depends.min_tokens,
        "skip_headings": cfg.depends.skip_headings,
        "directed_pairs_skipped_nested_or_short": skipped["nested"] + skipped["short"],
        "directed_pairs_skipped": {k: skipped[k] for k in ("nested", "short", "heading")},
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
            "checked_after": check_at,
            "limit": cfg.depends.stop_max_rate,
            "first_calls": failure_rates(js[: cfg.depends.stop_check_calls]),
            "all_calls": failure_rates(js),
            "stopped": stopped,
        },
        **mode_stats,
    }
    if grouped:  # calls, cache hits, tokens and seconds count LLM calls (grouped + re-asked), not judgements
        stats.update(usage)
        stats["edges_by_method"] = dict(Counter(e.method for e in edges))
    if not stopped:
        outputs = [lay.edges_depends_within, lay.depends_within_unsure, lay.depends_within_judgements]
        stats |= {"inputs_sha256": read, "outputs_sha256": sha256_by_name(lay.root, outputs)}
    else:
        keep_inputs_record(cfg, "g3_depends_within", stats)
        stats["parse_error_call_ids"] = sorted({j.llm_call_id for j in js if j.outcome == "parse_error"})  # cache-clean
    write_stage_stats(cfg, "g3_depends_within", "stats_g3", stats)
    record_stage(cfg, "g3", {"edges": len(edges), "calls": stats["calls"], "stopped": bool(stopped)})
    lay.running("g3").unlink(missing_ok=True)
    if stopped:
        raise StopRuleError(
            f"STOP: {STOP_MESSAGE}; see {lay.stats('g3_depends_within')}; "
            "`depgraph cache-clean` lists the cached bad answers",
            3,
        )
    return stats

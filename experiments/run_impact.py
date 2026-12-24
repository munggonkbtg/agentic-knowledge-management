"""Command line for the impact-finding baselines (experiments/impact/, docs/impact_eval_plan.md, decision 84).

    # BM25 only, on any corpus folder (units.jsonl from `depgraph ingest` or a run's corpus/)
    uv run python experiments/run_impact.py --corpus output/impact-corpus \
        --dataset ../kms-dataset/kubernetes --split dev --out experiments/impact/results/<date>

    # every method, on a base run built with G0-G2 (config/exp_impact.yaml): corpus, section vectors and edges from it
    uv run python experiments/run_impact.py --config config/exp_impact.yaml --split dev \
        --out experiments/impact/results/<date>

    # report.md from a results folder
    uv run python experiments/run_impact.py report --results experiments/impact/results/<date>

Methods (`--methods`): bm25; embed (G2's section vectors, query cut into pieces, best piece wins); rrf (BM25 + embed,
`--rrf-k`); graph (each `--graph-base` expanded over each edge set of impact.graph.EDGE_SETS, for every value of
`--seeds`, `--hops` and `--decay`: give several values to tune on dev); dest (as graph, plus the destination page's
sections as seeds at each `--dest-weight`, combined by each `--combine`; `--seeds 0` = destination seeds only); ledger
(each `--graph-base`; targets: the destination page's sections and the `--seeds` best; ranked by edge kind with
each `--ledger-weights` preset of impact.graph.LEDGER_PRESETS, LEDGER's Table 10 rows).
Every method but bm25 needs `--config`.
Only when named: ppr (personalised PageRank with HippoRAG 2's settings on each edge set; needs `--config`), random
(chance) and, with `--within-cases`, nearest (distance from the changed section in page order).

    # within-document task: one section changes, which other sections of the same page are affected?
    uv run python experiments/run_impact.py --config config/exp_impact.yaml --split dev \
        --within-cases ../kms-dataset/kubernetes/eval/within_doc/cases.jsonl --out experiments/impact/results/<date>

There the candidates are the page's other sections, and dest / ledger / ppr start from the changed section.
`--ledger-direction both` also ranks the sections a target points at (LEDGER's Alg. 2: upstream and downstream).

Writes `<out>/rows.jsonl` (one row per method, query and scorable event) and `<out>/summary.json`.
Use the dev split to choose methods and settings. Do not run test until the researcher says so.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # experiments/ is not an installed package

from depgraph.core.runrecord import REPO, file_sha256, git_commit, rel_path  # noqa: E402
from impact.audit_events import files_sha256, label_files  # noqa: E402
from impact.bm25 import BM25  # noqa: E402
from impact.false_alarms import SENSITIVITY, choose, gates_of, kinds_for, measure  # noqa: E402
from impact.harness import (  # noqa: E402
    KnowledgeBase,
    Method,
    build_within_cases,
    evaluate,
    load_cases,
    memo,
    rank_cases,
    relabel,
    summarise_groups,
)

ALL_METHODS = ("bm25", "embed", "rrf", "graph", "dest", "ledger")  # the default with --config
NAMED_ONLY = ("ppr", "nearest", "random", "grrf", "rm3")
NEED_CONFIG = {"embed", "rrf", "graph", "dest", "ledger", "ppr", "grrf", "rm3"}
GRAPH_METHODS = {"graph", "dest", "ledger", "ppr", "grrf"}


def _floats(text: str) -> list[float]:
    return [float(x) for x in text.split(",") if x.strip()]


def _ints(text: str) -> list[int]:
    return [int(x) for x in text.split(",") if x.strip()]


def _names(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="run_impact")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--corpus", type=Path, help="folder with units.jsonl (BM25 only)")
    src.add_argument("--config", type=Path, help="base run config: corpus, embeddings and edges from its output")
    ap.add_argument(
        "--dataset",
        type=Path,
        help="dataset folder (docs/, eval/incoming_documents/); default with --config: dataset.root",
    )
    ap.add_argument("--split", default="dev")
    ap.add_argument("--kb-prefix", default="kubernetes/docs/", help="prefix of document_path_in_kb")
    ap.add_argument("--id-prefix", default="content/en/docs/", help="dataset.yaml id_prefix")
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument(
        "--methods",
        type=_names,
        help=f"comma list of {','.join(ALL_METHODS)}; default: bm25 with --corpus, all with --config",
    )
    ap.add_argument("--queries", type=_names, default=["full", "diff"])
    ap.add_argument("--rrf-k", type=int, default=60)
    ap.add_argument("--graph-base", type=_names, default=["bm25", "embed", "rrf"], help="base methods to expand")
    ap.add_argument("--edge-sets", type=_names, help="names from impact.graph.EDGE_SETS; default: all without CONTAINS")
    ap.add_argument(
        "--random-graphs",
        type=int,
        default=0,
        help="per edge set, also this many `<set>~rand<i>` controls (impact.graph.shuffled_edges)",
    )
    ap.add_argument(
        "--gold-file",
        type=Path,
        help="JSONL of event_id, gold, drop (section ids): only these events, with these labels; `drop` leaves "
        "the candidates (impact/second_tier_gold.py)",
    )
    ap.add_argument("--seeds", type=_ints, default=[10], help="seeds per query (comma list = grid)")
    ap.add_argument("--hops", type=_ints, default=[1, 2])
    ap.add_argument("--decay", type=_floats, default=[0.5])
    ap.add_argument("--dest-weight", type=_floats, default=[1.0], help="seed score of destination sections (dest)")
    ap.add_argument("--combine", type=_names, default=["max"], help="max or sum (dest)")
    ap.add_argument(
        "--ledger-weights", type=_names, default=["default"], help="names from impact.graph.LEDGER_PRESETS (ledger)"
    )
    ap.add_argument(
        "--ledger-direction", type=_names, default=["impact"], help="impact (who is affected) and / or both (ledger)"
    )
    ap.add_argument(
        "--ledger-kinds",
        type=_names,
        help="edge kinds LEDGER walks, each a + list (e.g. CONTAINS+RELATED); default: all",
    )
    ap.add_argument("--budgets", type=_ints, default=[], help="token budgets: adds recall@<B>t (context packing)")
    ap.add_argument(
        "--within-cases", type=Path, help="within-document task: cases.jsonl of impact/within_doc.py, not the events"
    )
    ap.add_argument(
        "--extra-edges",
        type=Path,
        nargs="*",
        default=[],
        help="JSONL edge files of kinds the base run does not have (impact/nollm_edges.py: TERM between sections, "
        "COCHANGE between documents); each kind becomes an edge set of its own name",
    )
    ap.add_argument(
        "--grrf",
        nargs="*",
        default=[],
        help="grrf: one method per value; a value is a comma list of edge sets (A+B = one walk over both kinds), "
        "each set one more ranker in the RRF of bm25 and embed. COCHANGE ranks by document edges",
    )
    ap.add_argument("--only", type=_names, help="exact method names to keep (settings fixed before a test run)")
    ap.add_argument("--related-criterion", help="RELATED rule (default: related.load_criterion of the config)")
    ap.add_argument(
        "--depends-file", type=Path, help="DEPENDS from this G3 output (edges or judgements), not from the base run"
    )
    ap.add_argument("--depends-model", help="the LLM that judged --depends-file (its rows do not name it)")
    ap.add_argument("--out", type=Path)
    cut = ap.add_mutually_exclusive_group()  # false alarms (D4, docs/false_alarm_metric.md, decision 114)
    cut.add_argument(
        "--target-recall", type=float, help="choose cut-offs reaching this mean recall (dev only); write cutoffs.json"
    )
    cut.add_argument("--cutoffs", type=Path, help="apply the frozen cut-offs of this cutoffs.json")
    return ap


def build_methods(a: argparse.Namespace, kb: KnowledgeBase, queries: list[str]) -> tuple[dict[str, Method], dict]:
    """Methods by name, and what was used to build them (written into summary.json)."""
    wanted = a.methods or (list(ALL_METHODS) if a.config else ["bm25"])
    unknown = set(wanted) - set(ALL_METHODS) - set(NAMED_ONLY)
    if unknown:
        raise SystemExit(f"unknown methods {sorted(unknown)}; choose from {ALL_METHODS + NAMED_ONLY}")
    if "nearest" in wanted and not a.within_cases:
        raise SystemExit("nearest needs --within-cases: it ranks by distance from the changed section")
    if set(a.ledger_direction) - {"impact", "both"}:
        raise SystemExit("--ledger-direction takes impact and / or both")
    if not a.config and NEED_CONFIG & set(wanted):
        raise SystemExit(f"{sorted(NEED_CONFIG & set(wanted))} need --config (a base run with G2)")
    if "ledger" in wanted:  # checked before the slow embedding step
        from impact.graph import LEDGER_PRESETS

        bad = set(a.ledger_weights) - set(LEDGER_PRESETS)
        if bad:
            raise SystemExit(f"unknown --ledger-weights {sorted(bad)}; choose from {list(LEDGER_PRESETS)}")
    info: dict[str, Any] = {}
    index = BM25(kb.text)
    base: dict[str, Method] = {"bm25": memo(lambda query, _candidates: index.scores(query))}
    from impact.graph import nearest_method, page_rest, random_method

    dest_of = page_rest(kb.doc_of) if a.within_cases else None  # None: the sections that are not candidates
    plain: dict[str, Method] = {}
    if "random" in wanted:
        plain["random"] = random_method(a.seed)
    if dest_of is not None and "nearest" in wanted:
        plain["nearest"] = nearest_method({s: kb.units[s]["order"] for s in kb.doc_of}, dest_of)
    if not NEED_CONFIG & set(wanted):
        return {**({"bm25": base["bm25"]} if "bm25" in wanted else {}), **plain}, info

    from depgraph.clients.embedding import (
        embed_texts,
        embedding_token_count,
        embedding_token_offsets,
        load_section_embeddings,
    )
    from depgraph.core.config import load_config
    from depgraph.graph.related import criteria
    from impact.embedding import EmbeddingScores, encode_queries
    from impact.fusion import rrf_method
    from impact.graph import (
        EDGE_SETS,
        LEDGER_PRESETS,
        dest_graph_method,
        graph_method,
        impact_adjacency,
        ledger_method,
        load_edges,
        ppr_method,
        section_contains,
        shuffled_edges,
    )

    cfg = load_config(a.config)
    t0 = time.perf_counter()
    row_of, matrix = load_section_embeddings(cfg.layout, kb.doc_of, cfg.embedding)
    embed_info: dict[str, Any] = {}

    def embed(texts: list[str]) -> Any:
        vecs, got = embed_texts(cfg, texts)
        embed_info.update(got)
        return vecs

    encoded = encode_queries(
        queries,
        lambda t: embedding_token_count(cfg.embedding, t),
        cfg.embedding.max_tokens,
        embed,
        lambda t: embedding_token_offsets(cfg.embedding, t),
    )
    info["embed"] = {
        "model": cfg.embedding.model,
        "revision": cfg.embedding.revision,
        "dtype": cfg.embedding.dtype,
        "max_tokens": cfg.embedding.max_tokens,
        "query_pieces": sum(v.shape[0] for v in encoded.values()),
        "seconds": round(time.perf_counter() - t0, 1),
        **{k: v for k, v in embed_info.items() if k in ("texts", "cached", "embedded", "device", "encode_seconds")},
    }
    base["embed"] = memo(EmbeddingScores(row_of, matrix, encoded))
    base["rrf"] = memo(rrf_method([base["bm25"], base["embed"]], a.rrf_k))
    out = {**{m: base[m] for m in ("bm25", "embed", "rrf") if m in wanted}, **plain}
    if "rm3" in wanted:  # no graph: BM25 on the query expanded from RRF's best sections, alone and as a third ranker
        from impact.graph import rm3_method

        base["rm3"] = memo(rm3_method(base["rrf"], index, kb.text))
        out["rm3"] = base["rm3"]
        out["rrf3:rm3"] = rrf_method([base["bm25"], base["embed"], base["rm3"]], a.rrf_k)
    if not GRAPH_METHODS & set(wanted):
        return out, info

    rule_name = a.related_criterion or cfg.related.load_criterion
    rules = criteria(cfg.related.thresholds, cfg.related.top_k)
    if rule_name not in rules:
        raise SystemExit(f"RELATED criterion {rule_name!r} is not one of {sorted(rules)}")
    by_kind, edge_info = load_edges(cfg.layout, rules[rule_name], a.depends_file)
    if a.split != "dev" and edge_info.get("depends_file", {}).get("partial"):
        raise SystemExit("--depends-file holds judgements, maybe of an unfinished G3: dev only")
    sets = a.edge_sets or [s for s in EDGE_SETS if "CONTAINS" not in s]
    edges_of = dict(by_kind)  # by_kind itself stays as it was: LEDGER has no CONTAINS weight
    for path in a.extra_edges:  # kinds made without the base run (no-LLM experiments)
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                edges_of.setdefault(e["edge_type"], []).append(e)
    edge_sets = {**EDGE_SETS, **{k: (k,) for k in edges_of if k not in EDGE_SETS}}
    grrf_specs = [[s.strip() for s in spec.split(",") if s.strip()] for spec in a.grrf] if "grrf" in wanted else []
    for name in [s for spec in grrf_specs for s in spec] + sets:
        edge_sets.setdefault(name, tuple(name.split("+")))  # A+B: one walk over both kinds
    used = {k for s in [*sets, *(s for spec in grrf_specs for s in spec)] for k in edge_sets[s]}
    if "CONTAINS" in used:
        edges_of["CONTAINS"] = section_contains(cfg.layout, kb.doc_of)
    unknown_kinds = sorted(used - set(edges_of))
    if unknown_kinds:
        raise SystemExit(f"no edges of kind {unknown_kinds}: give their file with --extra-edges")
    edge_info["edges"].update({k: len(v) for k, v in edges_of.items()})
    skipped = [s for s in sets if not all(edges_of[k] for k in edge_sets[s])]
    variants = {"": edges_of}
    for i in range(1, a.random_graphs + 1):
        variants[f"~rand{i}"] = {k: shuffled_edges(v, kb.doc_of, a.seed * 1000 + i) for k, v in edges_of.items()}
    info["graph"] = {
        "related_criterion": rule_name,
        **edge_info,
        "edge_sets_skipped_no_edges": skipped,
        "random_graphs": a.random_graphs,
        "seeds": a.seeds,
        "hops": a.hops,
        "decay": a.decay,
        "normalisation": "min-max over candidates",
        **({"dest_weight": a.dest_weight, "combine": a.combine} if "dest" in wanted else {}),
    }
    for set_name, (tag, edges) in ((s, v) for s in sets if s not in skipped for v in variants.items()):
        kinds = edge_sets[set_name]
        if "COCHANGE" in kinds:
            continue  # document-level edges: only grrf ranks by them
        adj = impact_adjacency((e for k in kinds for e in edges[k]), kinds)
        label = set_name + tag
        for b in a.graph_base:
            for n in a.seeds:
                if "ppr" in wanted:
                    out[f"{b}+ppr:{label}/n{n}"] = ppr_method(base[b], adj, kb.doc_of, n, dest_of)
                for h in a.hops:
                    for d in a.decay:
                        if "graph" in wanted and n > 0:
                            out[f"{b}+{label}/n{n}/h{h}/d{d}"] = graph_method(base[b], adj, n, h, d)
                        if "dest" not in wanted:
                            continue
                        for w in a.dest_weight:
                            for c in a.combine:
                                out[f"{b}+dest:{label}/n{n}/h{h}/d{d}/w{w}/{c}"] = dest_graph_method(
                                    base[b], adj, kb.doc_of, n, h, d, w, c, dest_of
                                )
    if grrf_specs:
        from impact.graph import doc_rank_method, doc_weights, graph_rank_method

        info["grrf"] = {"specs": a.grrf, "rankers": "bm25, embed, then one per edge set", "rrf_k": a.rrf_k}
        for tag, edges in variants.items():
            for spec in grrf_specs:
                for n in a.seeds:
                    for h in a.hops:
                        for d in a.decay:
                            rankers = []
                            for set_name in spec:
                                kinds = edge_sets[set_name]
                                if kinds == ("COCHANGE",):
                                    w = doc_weights(edges["COCHANGE"])
                                    rankers.append(doc_rank_method(base["rrf"], w, kb.doc_of, n, dest_of))
                                else:
                                    adj = impact_adjacency((e for k in kinds for e in edges[k]), kinds)
                                    rankers.append(graph_rank_method(base["rrf"], adj, kb.doc_of, n, h, d, dest_of))
                            name = f"grrf:{','.join(spec)}{tag}/n{n}/h{h}/d{d}"
                            out[name] = rrf_method([base["bm25"], base["embed"], *rankers], a.rrf_k)
                            if len(spec) == 1:  # the graph's ranking alone, to see what it holds
                                out[f"graphrank:{spec[0]}{tag}/n{n}/h{h}/d{d}"] = rankers[0]
    if "ledger" in wanted:  # one hop, all kinds at once; a kind with no edges adds nothing (DEPENDS before G3 / G4)
        from impact.graph import both_ways

        if a.ledger_kinds and any("CONTAINS" in ks for ks in a.ledger_kinds):
            edges_of.setdefault("CONTAINS", section_contains(cfg.layout, kb.doc_of))
        adjs = {k: impact_adjacency(edges_of[k], (k,)) for k in [*by_kind, "CONTAINS"] if k in edges_of}
        kind_sets = (
            {f"[{ks}]": tuple(ks.split("+")) for ks in a.ledger_kinds} if a.ledger_kinds else {"": tuple(by_kind)}
        )
        directed = {"impact": adjs, "both": {k: both_ways(v) for k, v in adjs.items()}}
        info["ledger"] = {
            "weights": {p: LEDGER_PRESETS[p] for p in a.ledger_weights},
            "seeds": a.seeds,
            "direction": a.ledger_direction,
            "kinds_with_edges": [k for k, v in by_kind.items() if v],
        }
        for b in a.graph_base:
            for n in a.seeds:  # n 0: the destination page alone is the target
                for p in a.ledger_weights:  # "default" / "impact" keep the names of runs before the options
                    for way in a.ledger_direction:
                        name = (
                            f"{b}+ledger" + ("" if p == "default" else f":{p}") + ("" if way == "impact" else "~both")
                        )
                        for tag, kinds in kind_sets.items():
                            out[f"{name}{tag}/n{n}"] = ledger_method(
                                base[b], {k: directed[way][k] for k in kinds}, kb.doc_of, n, LEDGER_PRESETS[p], dest_of
                            )
    return out, info


def _brief(m: dict[str, Any]) -> dict[str, Any]:
    """A sensitivity row: the cut-off, the recall it gives and what it flags on the events with no gold."""
    if m["cutoff"] is None:
        return {"cutoff": None, "recall_all_ranked": m["recall_all_ranked"]}
    ng = m["no_gold"]["all"]
    return {
        "cutoff": m["cutoff"],
        "recall": m["scorable"]["recall"],
        "no_gold_flagged_mean": ng.get("flagged_mean"),
        "no_gold_none_flagged_share": ng.get("none_flagged_share"),
    }


def run(argv: Sequence[str]) -> int:
    a = build_parser().parse_args(argv)
    if (a.depends_file is None) != (a.depends_model is None):
        raise SystemExit("--depends-file and --depends-model go together")
    if a.target_recall is not None and a.split != "dev":
        raise SystemExit(
            "cut-offs are chosen on dev only: --target-recall needs --split dev; apply them with --cutoffs"
        )
    if a.target_recall is not None and not 0 < a.target_recall <= 1:
        raise SystemExit("--target-recall must be in (0, 1]")
    frozen = json.loads(a.cutoffs.read_text(encoding="utf-8")) if a.cutoffs else None
    dataset, corpus, cfg_file = a.dataset, a.corpus, None
    if a.config:
        from depgraph.core.config import load_config

        cfg = load_config(a.config)
        corpus, dataset, cfg_file = cfg.layout.corpus, dataset or cfg.dataset.root, cfg.config_file
    tokens: dict[str, int] | None = None
    if a.budgets:  # section sizes as G0 counted them
        if not a.config:
            raise SystemExit("--budgets needs --config: token counts come from the base run's nodes.jsonl")
        nodes = map(json.loads, cfg.layout.nodes.read_text(encoding="utf-8").splitlines())
        tokens = {n["node_id"]: n["n_tokens"] for n in nodes if n["node_type"] == "Section"}
    if dataset is None:
        raise SystemExit("--dataset is required with --corpus")
    if a.within_cases:
        if a.gold_file or a.cutoffs or a.target_recall is not None:
            raise SystemExit("--within-cases does not go with --gold-file, --target-recall or --cutoffs")
        kb = KnowledgeBase.load(corpus)
        lines = a.within_cases.read_text(encoding="utf-8").splitlines()
        cases = build_within_cases(kb, [json.loads(x) for x in lines if x.strip()], a.split)
    else:
        kb, cases = load_cases(
            corpus, dataset / "eval" / "incoming_documents", a.split, dataset / "docs", a.kb_prefix, a.id_prefix
        )
    if a.gold_file:
        given = {r["event_id"]: r for r in map(json.loads, a.gold_file.read_text(encoding="utf-8").splitlines())}
        missing = sorted(set(given) - {c.event.event_id for c in cases})
        if missing:
            raise SystemExit(f"--gold-file events not in split {a.split}: {missing}")
        cases = relabel(cases, given)
    scorable = [c for c in cases if c.gold]
    # every case, not only scorable ones: rank_cases ranks them all (false alarms, decision 114)
    methods, info = build_methods(a, kb, [c.queries[q] for c in cases for q in a.queries])
    if a.only:
        missing = [m for m in a.only if m not in methods]
        if missing:
            raise SystemExit(f"--only names not built by these settings: {missing}")
        methods = {m: methods[m] for m in a.only}

    rows, summary, seconds = [], {}, {}
    alarms: dict[str, Any] = {}
    cutoffs: dict[str, Any] = {}
    gate_method = methods.get("embed") if (a.target_recall is not None or frozen) else None
    gates = {q: gates_of(rank_cases(cases, gate_method, q)) for q in a.queries} if gate_method else {}
    for name, method in methods.items():
        for query in a.queries:
            t0 = time.perf_counter()
            ranked = rank_cases(cases, method, query)
            got = evaluate(cases, method, query, kb.doc_of, ranked, tokens, a.budgets)
            seconds[f"{name}/{query}"] = round(time.perf_counter() - t0, 2)
            rows += [{"method": name, "query": query, **r} for r in got]
            summary[f"{name}/{query}"] = summarise_groups(got, a.seed)
            key = f"{name}/{query}"
            if a.target_recall is not None:
                alarms[key], cutoffs[key] = {}, {}
                for kind in kinds_for(name, bool(gates)):
                    g = gates.get(query) if kind == "gate" else None
                    rule = choose(kind, cases, ranked, a.target_recall, g)
                    cutoffs[key][kind] = rule
                    alarms[key][kind] = measure(rule, cases, ranked, kb.doc_of, g, a.seed)
                    alarms[key][kind]["sensitivity"] = {
                        str(r): _brief(measure(choose(kind, cases, ranked, r, g), cases, ranked, kb.doc_of, g, a.seed))
                        for r in SENSITIVITY
                    }
            elif frozen is not None and key in frozen["cutoffs"]:
                alarms[key] = {
                    kind: measure(rule, cases, ranked, kb.doc_of, gates.get(query) if kind == "gate" else None, a.seed)
                    for kind, rule in frozen["cutoffs"][key].items()
                    if kind != "gate" or query in gates
                }
    incoming = dataset / "eval" / "incoming_documents"
    report = {
        "task": "within-document" if a.within_cases else "cross-document",
        "split": a.split,
        "corpus": rel_path(corpus),  # relative to the repository (decision 113)
        # where the numbers came from (QA-023, decision 113)
        "code_commit": git_commit(REPO),
        "dataset_commit": git_commit(dataset),
        "labels_sha256": file_sha256(a.within_cases)
        if a.within_cases
        else files_sha256(label_files(incoming, a.split), incoming),
        "config": rel_path(cfg_file),  # copied into the results folder as config.yaml
        "config_sha256": file_sha256(cfg_file),
        **({"gold_file_sha256": file_sha256(a.gold_file)} if a.gold_file else {}),
        "seed": a.seed,
        "embedding_model": f"{info['embed']['model']}@{info['embed']['revision']}" if "embed" in info else None,
        "depends_model": a.depends_model,
        "command": [str(x) for x in argv],
        "sections": len(kb.doc_of),
        "events": len(cases),
        "scorable_events": len(scorable),
        "events_with_a_diff_query": sum(c.queries["diff"] != c.queries["full"] for c in cases),
        "methods": info,
        "seconds": seconds,
        "summary": summary,
    }
    if alarms:
        report["false_alarms"] = {
            "target_recall": a.target_recall if a.target_recall is not None else (frozen or {}).get("target_recall"),
            "cutoffs_from": "chosen on this run" if a.target_recall is not None else rel_path(a.cutoffs),
            "methods": alarms,
        }
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        if cfg_file is not None:
            shutil.copyfile(cfg_file, a.out / "config.yaml")
        with (a.out / "rows.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        (a.out / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if cutoffs:
            frozen_out = {
                "split": a.split,
                "target_recall": a.target_recall,
                **{k: report[k] for k in ("code_commit", "dataset_commit", "labels_sha256", "config_sha256")},
                "cutoffs": cutoffs,
            }
            (a.out / "cutoffs.json").write_text(json.dumps(frozen_out, indent=2) + "\n", encoding="utf-8")
    brief = {
        k: {m: v["all"].get(m) for m in ("recall@3", "recall@10", "recall@50", "reciprocal_rank")}
        for k, v in summary.items()
    }
    print(json.dumps(brief, indent=1))
    return 0


def report(argv: Sequence[str]) -> int:
    from impact.report import write_report

    ap = argparse.ArgumentParser(prog="run_impact report")
    ap.add_argument("--results", type=Path, required=True, help="folder with summary.json and rows.jsonl")
    ap.add_argument("--worst", type=int, default=10, help="events listed per method")
    ap.add_argument("--worst-query", default="diff", help="query kind whose misses are listed")
    a = ap.parse_args(argv)
    path = write_report(a.results, a.worst, a.worst_query)
    print(path)
    return 0


COMMANDS: dict[str, Callable[[Sequence[str]], int]] = {"run": run, "report": report}


def main(argv: Sequence[str] | None = None) -> int:
    from depgraph.core.errors import DepgraphError

    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args and args[0] in COMMANDS:
            return COMMANDS[args[0]](args[1:])
        return run(args)  # no command: run (the form the plan's commands use)
    except DepgraphError as e:  # a STOP message, not a traceback
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    raise SystemExit(main())

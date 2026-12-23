"""Candidate pool for the "dependent" label tier: per fact, the sections of other pages a judge has to read.

A dependent is a section that does not state the fact's old value but goes wrong when the value changes; the
dataset's `must_flag_units` hold only the sections that state it. Labels are per FACT (events of one fact share
them), so the pool is the union over the fact's superseding / conflicting events of:
- the `--top` best of bm25, embed and rrf, for the `full` and the `diff` query;
- one hop over REFERENCES / RELATED from the must_flag sections (impact direction, `impact_adjacency`);
- one hop over DEPENDS from them, when `--depends-file` is given (G3 / G4 output, maybe partial);
- `--random` sections drawn with the seed: controls for how often the judge says yes to anything.
Left out: the fact's must_flag sections and every section of its events' destination pages.

Writes <out>/key.jsonl (item id, fact, section, `pool_sources`: never shown to a judge) and <out>/items/fact_NN.md
(what a judge reads: the fact, then each candidate section, in item-id order so the source cannot be guessed).

    uv run python experiments/impact/dependent_pool.py --config config/exp_impact.yaml --split dev \
        --out ../kms-dataset/kubernetes/eval/llm_outputs/8.1_dependent/dev
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # experiments/

import run_impact  # noqa: E402
from depgraph.clients import embedding as emb_client  # noqa: E402
from depgraph.core.config import load_config  # noqa: E402
from depgraph.graph.related import criteria  # noqa: E402
from impact.graph import impact_adjacency, load_edges  # noqa: E402
from impact.harness import load_cases, rank_cases  # noqa: E402


def _no_model(*_a: object, **_k: object) -> NoReturn:
    raise SystemExit("a query is not in the embedding cache: run run_impact.py on this split first")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--random", type=int, default=5)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--depends-file", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()

    emb_client._encode = _no_model  # never load the embedding model here: G3 / G4 may be using the machine
    cfg = load_config(a.config)
    dataset = cfg.dataset.root
    kb, cases = load_cases(
        cfg.corpus_dir,
        dataset / "eval/incoming_documents",
        a.split,
        dataset / "docs",
        "kubernetes/docs/",
        "content/en/docs/",
    )
    facts = {}  # event id -> target_fact of the dataset's event record
    for line in (dataset / "eval/rq3/synthetic_events.jsonl").open(encoding="utf-8"):
        e = json.loads(line)
        facts[e["event_id"]] = e["target_fact"]
    cases = [c for c in cases if c.gold and c.event.event_id in facts and c.event.classification != "additive"]

    queries = ["full", "diff"]
    args = run_impact.build_parser().parse_args(["--config", str(a.config), "--methods", "bm25,embed,rrf"])
    methods, _ = run_impact.build_methods(args, kb, list(dict.fromkeys(c.queries[q] for c in cases for q in queries)))
    rule_name, rules = cfg.related.load_criterion, criteria(cfg.related.thresholds, cfg.related.top_k)
    if rule_name not in rules:
        raise SystemExit(f"RELATED criterion {rule_name!r} is not one of {sorted(rules)}")
    by_kind, edge_info = load_edges(cfg.layout, rules[rule_name], a.depends_file)
    adj = {k: impact_adjacency(by_kind[k], (k,)) for k in by_kind}

    by_fact = defaultdict(list)
    for c in cases:
        by_fact[facts[c.event.event_id]["fact_id"]].append(c)
    sources: dict[tuple[str, str], set[str]] = defaultdict(set)
    for name, method in methods.items():
        for q in queries:
            ranked = rank_cases(cases, method, q)
            for c in cases:
                for s, _ in ranked[c.event.event_id][: a.top]:
                    sources[facts[c.event.event_id]["fact_id"], s].add(f"{name}/{q}")
    rng = random.Random(a.seed)
    all_sections = sorted(kb.doc_of)
    left_out = {}
    for fid, cs in sorted(by_fact.items()):
        gold = set().union(*(c.gold for c in cs))
        dest = {c.event.dest_doc_id for c in cs}
        left_out[fid] = gold | {s for s in all_sections if kb.doc_of[s] in dest}
        for kind, reach in adj.items():
            for g in gold:
                for s in reach.get(g, ()):
                    sources[fid, s].add(f"{kind}/1hop")
        for s in rng.sample(all_sections, a.random):
            sources[fid, s].add("random")

    key, per_fact = [], defaultdict(list)
    for (fid, s), src in sources.items():
        if s in left_out[fid] or s not in kb.doc_of:
            continue
        item = hashlib.sha256(f"{fid}|{s}".encode()).hexdigest()[:10]
        key.append({"item_id": item, "fact_id": fid, "section": s, "pool_sources": sorted(src)})
        per_fact[fid].append((item, s))
    key.sort(key=lambda r: (r["fact_id"], r["item_id"]))

    (a.out / "items").mkdir(parents=True, exist_ok=True)
    with (a.out / "key.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in key:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for n, (fid, items) in enumerate(sorted(per_fact.items()), 1):
        fact = facts[by_fact[fid][0].event.event_id]
        known = sorted(set().union(*(c.gold for c in by_fact[fid])))
        out = [
            f"# Dependent check, fact {n:02d} ({len(items)} items)\n",
            f"## The fact\n\n- Fact: {fact['description']}\n- Value in the knowledge base: `{fact['old_value']}`\n"
            "- The change: this value is replaced by a different one.\n\n"
            "Sections already known to state the value (context only, do not judge):\n",
            *(f"- `{g}`\n" for g in known),
        ]
        for item, s in sorted(items):
            out.append(f"\n## Item {item}\n\nSection `{s}`\n\n````markdown\n{kb.text[s]}\n````\n")
        (a.out / "items" / f"fact_{n:02d}.md").write_text("".join(out), encoding="utf-8")
    sizes = sorted(len(v) for v in per_fact.values())
    print(
        json.dumps(
            {
                "facts": len(per_fact),
                "items": len(key),
                "per_fact_min_median_max": [sizes[0], sizes[len(sizes) // 2], sizes[-1]],
                "edges": edge_info.get("edges"),
                "by_source": {
                    k: sum(k in r["pool_sources"] for r in key)
                    for k in sorted({x for r in key for x in r["pool_sources"]})
                },
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

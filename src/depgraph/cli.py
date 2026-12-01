"""Command line: `depgraph --config config/dev.yaml <stage>`. Stages run one at a time."""

from __future__ import annotations

import argparse
import json
import sys

from .config import ENV_VAR, load_config


def _print_summary(stats: dict) -> None:
    keep = {k: v for k, v in stats.items() if k not in ("environment", "scope")}
    print(json.dumps(keep, indent=2, ensure_ascii=False)[:6000])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="depgraph", description="document dependency graph pilot")
    p.add_argument("--config", help=f"YAML config (or set {ENV_VAR})")
    sub = p.add_subparsers(dest="stage", required=True)
    g0 = sub.add_parser("g0", help="dataset checksum, corpus statistics, environment checks")
    g0.add_argument("--no-env", action="store_true", help="skip Ollama / tokenizer / Neo4j checks")
    g1 = sub.add_parser("g1", help="structural nodes and edges (CONTAINS, REFERENCES)")
    g1.add_argument("--force", action="store_true", help="rebuild even if outputs match the inputs")
    g2 = sub.add_parser("g2", help="e5 embeddings and RELATED edges")
    g2.add_argument("--force", action="store_true", help="re-embed even if embeddings match the nodes")
    sub.add_parser("g3", help="DEPENDS within documents (LLM, cached)")
    g4 = sub.add_parser("g4", help="DEPENDS across documents: def-use, candidates, counterfactual (LLM, cached)")
    g4.add_argument("--candidates-only", action="store_true",
                    help="stop after def-use and candidate matching (no counterfactual calls)")
    sub.add_parser("g5", help="load this run into Neo4j (credentials from .env) and run the checks")
    mcs = sub.add_parser("model-check-sheet", help="sample the 30 model-check pairs and write the labelling sheet")
    mcs.add_argument("--reviewers", default="", help="comma-separated names: one sheet copy per reviewer")
    args = p.parse_args(argv)

    cfg = load_config(args.config)

    if args.stage == "g0":
        from .g0_corpus import run_g0
        stats = run_g0(cfg, check_env=not args.no_env)
        _print_summary(stats)
        if not stats["checksum"]["ok"]:
            print("STOP: dataset checksum does not match MANIFEST.json", file=sys.stderr)
            return 2
        return 0

    if args.stage == "g1":
        from .g1_structural import run_g1
        stats = run_g1(cfg, force=args.force)
        _print_summary(stats)
        return 0

    if args.stage == "g3":
        from .g3_depends_within import StopRule, run_g3
        try:
            stats = run_g3(cfg)
        except StopRule:
            print("STOP: parse failures or missing evidence over the limit in the first calls; "
                  f"see {cfg.out_dir / 'stats' / 'g3_depends_within.json'}", file=sys.stderr)
            return 3
        _print_summary(stats)
        return 0

    if args.stage == "g4":
        from .g4_depends_cross import StopRule as G4Stop, run_g4
        try:
            stats = run_g4(cfg, candidates_only=args.candidates_only)
        except G4Stop as e:
            reason = ("post-G4 checkpoint: fewer than 0.1 cross-document DEPENDS per section" if e.code == 4
                      else "parse failures or missing evidence over the limit in the first calls")
            print(f"STOP: {reason}; see {cfg.out_dir / 'stats' / 'g4_depends_cross.json'}", file=sys.stderr)
            return int(e.code)
        _print_summary(stats)
        return 0

    if args.stage == "g5":
        from .g5_neo4j import G5Error, run_g5
        try:
            stats = run_g5(cfg)
        except G5Error as e:
            if isinstance(e.code, str):
                print(e.code, file=sys.stderr)
                return 2
            print(f"STOP: Neo4j checks failed; see {cfg.out_dir / 'stats' / 'g5_neo4j.json'}", file=sys.stderr)
            return 3
        _print_summary({k: v for k, v in stats.items() if k != "neo4j"})
        return 0

    if args.stage == "model-check-sheet":
        from .model_check import build_sheet
        reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
        stats = build_sheet(cfg, cfg.paths.model_check, reviewers)
        _print_summary(stats)
        return 0

    if args.stage == "g2":
        from .g2_related import run_g2
        stats = run_g2(cfg, force=args.force)
        _print_summary(stats)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())

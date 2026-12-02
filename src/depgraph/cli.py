"""Command line: `depgraph --config config/dev.yaml <stage>`. Stages run one at a time."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from depgraph.config import ENV_VAR, load_config


def _print_summary(stats: dict) -> None:
    keep = {k: v for k, v in stats.items() if k not in ("environment", "scope")}
    print(json.dumps(keep, indent=2, ensure_ascii=False)[:6000])


_LOG_HANDLER = "depgraph-cli"


def _setup_logging() -> None:
    """Progress lines from the stages go to stderr as plain text; stdout keeps the JSON summary only.

    Only the `depgraph` logger is configured, so library INFO logs (httpx logs every request) stay hidden."""
    log = logging.getLogger("depgraph")
    if not any(h.get_name() == _LOG_HANDLER for h in log.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.set_name(_LOG_HANDLER)
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def main(argv: list[str] | None = None) -> int:
    from depgraph.infra.llm import LLMError

    try:
        return _main(argv)
    except LLMError as e:
        # an unreachable or misconfigured LLM server is a setup problem: a clear message, no traceback
        print(f"LLM error: {e}", file=sys.stderr)
        return 2


def _main(argv: list[str] | None) -> int:
    # Windows consoles default to cp1252; reports contain Thai and symbols such as ×
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    _setup_logging()
    p = argparse.ArgumentParser(prog="depgraph", description="document dependency graph pilot")
    p.add_argument("--config", help=f"YAML config (or set {ENV_VAR})")
    sub = p.add_subparsers(dest="stage", required=True)
    g0 = sub.add_parser("g0", help="ingest dataset.root into the run's corpus, statistics, environment checks")
    g0.add_argument("--no-env", action="store_true", help="skip LLM server / tokenizer / Neo4j checks")
    g1 = sub.add_parser("g1", help="structural nodes and edges (CONTAINS, REFERENCES)")
    g1.add_argument("--force", action="store_true", help="rebuild even if outputs match the inputs")
    g2 = sub.add_parser("g2", help="e5 embeddings and RELATED edges")
    g2.add_argument("--force", action="store_true", help="re-embed even if embeddings match the nodes")
    sub.add_parser("g3", help="DEPENDS within documents (LLM, cached)")
    g4 = sub.add_parser("g4", help="DEPENDS across documents: def-use, candidates, counterfactual (LLM, cached)")
    g4.add_argument(
        "--candidates-only",
        action="store_true",
        help="stop after def-use and candidate matching (no counterfactual calls)",
    )
    sub.add_parser(
        "check-llm", help="check the LLM endpoint (VPN up? model served? one tiny call); exit 0 ok, 2 not ok"
    )
    sub.add_parser("g5", help="load this run into Neo4j (credentials from .env) and run the checks")
    mcs = sub.add_parser(
        "model-check-sheet", help="sample the first 30 model-check pairs and write the labelling sheet"
    )
    mcs.add_argument("--reviewers", default="", help="comma-separated names: one sheet copy per reviewer")
    sub.add_parser(
        "model-check-extend", help="add the model_check.extra pairs as batch 2 (own sheet; first sheet kept)"
    )
    mcr = sub.add_parser(
        "model-check-run", help="run one model-check variant on all pairs in pairs.jsonl (LLM, cached)"
    )
    mcr.add_argument("--variant", required=True, help="a key of model_check.variants")
    mcr.add_argument("--repeat", type=int, default=0, help="0 = main run; 1, 2, ... = stability re-runs")
    mrep = sub.add_parser("model-check-report", help="summarise all variant runs against the human labels")
    mrep.add_argument("--candidates-file", default=None, help="candidates.jsonl used for the G4 time estimate")
    ing = sub.add_parser("ingest", help="raw markdown dataset folder -> corpus files (documents, units, edges)")
    ing.add_argument("--dataset", required=True, help="dataset folder: docs/ (+ dataset.yaml, site files)")
    ing.add_argument("--out", default=None, help="output folder (default: output/<run_id>/corpus from --config)")
    par = sub.add_parser("parity-check", help="compare an ingest output with a reference corpus (e.g. v0.2)")
    par.add_argument("--corpus", required=True, help="ingest output folder")
    par.add_argument("--against", required=True, help="reference folder with documents/units/edges.jsonl")
    args = p.parse_args(argv)

    if args.stage == "parity-check":
        from pathlib import Path

        from depgraph.pipeline.parity import parity_check

        res = parity_check(Path(args.corpus), Path(args.against))
        print(json.dumps(res, indent=2, ensure_ascii=False)[:20000])
        return 0 if res["identical"] else 3

    if args.stage == "ingest":
        from pathlib import Path

        from depgraph.pipeline.ingest import IngestError, run_ingest

        out = Path(args.out) if args.out else load_config(args.config).out_dir / "corpus"
        try:
            stats = run_ingest(Path(args.dataset), out)
        except IngestError as e:
            print(e.code, file=sys.stderr)
            return 2
        _print_summary(stats)
        return 0

    cfg = load_config(args.config)

    if args.stage == "check-llm":
        from depgraph.infra.envcheck import check_llm

        res = check_llm(cfg)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        if not res.get("ok"):
            print(f"LLM check failed: {res.get('error', 'see output')}", file=sys.stderr)
            return 2
        return 0

    if args.stage in ("g0", "g1"):
        from depgraph.infra.corpus import CorpusMissing
        from depgraph.pipeline.ingest import IngestError

        try:
            if args.stage == "g0":
                from depgraph.pipeline.g0_corpus import run_g0

                stats = run_g0(cfg, check_env=not args.no_env)
            else:
                from depgraph.pipeline.g1_structural import run_g1

                stats = run_g1(cfg, force=args.force)
        except (IngestError, CorpusMissing) as e:
            print(e.code, file=sys.stderr)
            return 2
        _print_summary(stats)
        return 0

    if args.stage == "g3":
        from depgraph.pipeline.common import StopRule
        from depgraph.pipeline.g3_depends_within import run_g3

        try:
            stats = run_g3(cfg)
        except StopRule:
            print(
                "STOP: parse failures or missing evidence over the limit in the first calls; "
                f"see {cfg.out_dir / 'stats' / 'g3_depends_within.json'}",
                file=sys.stderr,
            )
            return 3
        _print_summary(stats)
        return 0

    if args.stage == "g4":
        from depgraph.pipeline.common import StopRule
        from depgraph.pipeline.g4_depends_cross import run_g4

        try:
            stats = run_g4(cfg, candidates_only=args.candidates_only)
        except StopRule as e:
            reason = (
                "post-G4 checkpoint: fewer than 0.1 cross-document DEPENDS per section"
                if e.code == 4
                else "parse failures or missing evidence over the limit in the first calls"
            )
            print(f"STOP: {reason}; see {cfg.out_dir / 'stats' / 'g4_depends_cross.json'}", file=sys.stderr)
            return e.code if isinstance(e.code, int) else 1
        _print_summary(stats)
        return 0

    if args.stage == "g5":
        from depgraph.pipeline.g5_neo4j import G5Error, run_g5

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
        from depgraph.model_check.sheet import build_sheet

        reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
        stats = build_sheet(cfg, cfg.paths.model_check, reviewers)
        _print_summary(stats)
        return 0

    if args.stage == "model-check-extend":
        from depgraph.model_check.sheet import build_extra_sheet

        _print_summary(build_extra_sheet(cfg, cfg.paths.model_check))
        return 0

    if args.stage == "model-check-run":
        from depgraph.model_check.run import run_variant

        _print_summary(run_variant(cfg, args.variant, args.repeat))
        return 0

    if args.stage == "model-check-report":
        from pathlib import Path as _P

        from depgraph.model_check.run import build_report

        build_report(cfg, _P(args.candidates_file) if args.candidates_file else None)
        print((cfg.paths.model_check / "report.md").read_text(encoding="utf-8"))
        return 0

    if args.stage == "g2":
        from depgraph.pipeline.g2_related import run_g2

        stats = run_g2(cfg, force=args.force)
        _print_summary(stats)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())

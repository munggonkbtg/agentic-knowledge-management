"""Command line: `depgraph --config config/dev.yaml <stage>`. Stages run one at a time."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from depgraph.config import ENV_VAR, Config, load_config


def _print_summary(stats: dict) -> None:
    keep = {k: v for k, v in stats.items() if k not in ("environment", "scope")}
    print(json.dumps(keep, indent=2, ensure_ascii=False))  # whole, so stdout stays valid JSON (decision 60)


_LOG_HANDLER = "depgraph-cli"


def _setup_logging(verbose: bool = False) -> None:
    """Progress lines from the stages go to stderr as plain text; stdout keeps the JSON summary only.

    Only the `depgraph` logger is configured, so library INFO logs (httpx logs every request) stay hidden."""
    log = logging.getLogger("depgraph")
    if not any(h.get_name() == _LOG_HANDLER for h in log.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.set_name(_LOG_HANDLER)
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    log.propagate = False


# ---------------------------------------------------------------- command handlers
# Each handler runs one command and returns its exit code. Imports stay inside the handlers so that `depgraph g1`
# does not load torch, neo4j or httpx. Errors are not caught here: main() turns them into a message and exit code.


def _parity_check(args: argparse.Namespace) -> int:
    from depgraph.pipeline.parity import parity_check

    res = parity_check(Path(args.corpus), Path(args.against))
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["identical"] else 3


def _ingest(args: argparse.Namespace) -> int:
    from depgraph.pipeline.ingest import run_ingest

    out = Path(args.out) if args.out else load_config(args.config).out_dir / "corpus"
    _print_summary(run_ingest(Path(args.dataset), out))
    return 0


def _check_llm(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.infra.envcheck import check_llm

    res = check_llm(cfg)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if not res.get("ok"):
        print(f"LLM check failed: {res.get('error', 'see output')}", file=sys.stderr)
        return 2
    return 0


def _g0(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g0_corpus import run_g0

    _print_summary(run_g0(cfg, check_env=not args.no_env))
    return 0


def _g1(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g1_structural import run_g1

    _print_summary(run_g1(cfg, force=args.force))
    return 0


def _g2(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g2_related import run_g2

    _print_summary(run_g2(cfg, force=args.force))
    return 0


def _g3(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g3_depends_within import run_g3

    _print_summary(run_g3(cfg))
    return 0


def _g4(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g4_depends_cross import run_g4

    _print_summary(run_g4(cfg, candidates_only=args.candidates_only))
    return 0


def _g5(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.g5_neo4j import run_g5

    stats = run_g5(cfg)
    _print_summary({k: v for k, v in stats.items() if k != "neo4j"})
    return 0


def _model_check_sheet(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.model_check.sheet import build_sheet

    reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
    _print_summary(build_sheet(cfg, cfg.paths.model_check, reviewers))
    return 0


def _model_check_extend(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.model_check.sheet import build_extra_sheet

    _print_summary(build_extra_sheet(cfg, cfg.paths.model_check))
    return 0


def _model_check_run(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.model_check.run import run_variant

    _print_summary(run_variant(cfg, args.variant, args.repeat))
    return 0


def _model_check_report(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.model_check.run import build_report

    build_report(cfg, Path(args.candidates_file) if args.candidates_file else None)
    print((cfg.paths.model_check / "report.md").read_text(encoding="utf-8"))
    return 0


# ---------------------------------------------------------------- parser
# set_defaults(handler=..., needs_config=...): with needs_config the handler gets (args, cfg), else (args).


def _add_stage_parsers(sub: argparse._SubParsersAction) -> None:
    g0 = sub.add_parser("g0", help="ingest dataset.root into the run's corpus, statistics, environment checks")
    g0.add_argument("--no-env", action="store_true", help="skip LLM server / tokenizer / Neo4j checks")
    g1 = sub.add_parser("g1", help="structural nodes and edges (CONTAINS, REFERENCES)")
    g1.add_argument("--force", action="store_true", help="rebuild even if outputs match the inputs")
    g2 = sub.add_parser("g2", help="e5 embeddings and RELATED edges")
    g2.add_argument("--force", action="store_true", help="re-embed even if embeddings match the nodes")
    g3 = sub.add_parser("g3", help="DEPENDS within documents (LLM, cached)")
    g4 = sub.add_parser("g4", help="DEPENDS across documents: def-use, candidates, counterfactual (LLM, cached)")
    g4.add_argument(
        "--candidates-only",
        action="store_true",
        help="stop after def-use and candidate matching (no counterfactual calls)",
    )
    llm = sub.add_parser(
        "check-llm", help="check the LLM endpoint (VPN up? model served? one tiny call); exit 0 ok, 2 not ok"
    )
    g5 = sub.add_parser("g5", help="load this run into Neo4j (credentials from .env) and run the checks")
    for parser, handler in ((g0, _g0), (g1, _g1), (g2, _g2), (g3, _g3), (g4, _g4), (llm, _check_llm), (g5, _g5)):
        parser.set_defaults(handler=handler, needs_config=True)


def _add_model_check_parsers(sub: argparse._SubParsersAction) -> None:
    mcs = sub.add_parser(
        "model-check-sheet", help="sample the first 30 model-check pairs and write the labelling sheet"
    )
    mcs.add_argument("--reviewers", default="", help="comma-separated names: one sheet copy per reviewer")
    mce = sub.add_parser(
        "model-check-extend", help="add the model_check.extra pairs as batch 2 (own sheet; first sheet kept)"
    )
    mcr = sub.add_parser(
        "model-check-run", help="run one model-check variant on all pairs in pairs.jsonl (LLM, cached)"
    )
    mcr.add_argument("--variant", required=True, help="a key of model_check.variants")
    mcr.add_argument("--repeat", type=int, default=0, help="0 = main run; 1, 2, ... = stability re-runs")
    mrep = sub.add_parser("model-check-report", help="summarise all variant runs against the human labels")
    mrep.add_argument("--candidates-file", default=None, help="candidates.jsonl used for the G4 time estimate")
    for parser, handler in (
        (mcs, _model_check_sheet),
        (mce, _model_check_extend),
        (mcr, _model_check_run),
        (mrep, _model_check_report),
    ):
        parser.set_defaults(handler=handler, needs_config=True)


def _add_corpus_parsers(sub: argparse._SubParsersAction) -> None:
    ing = sub.add_parser("ingest", help="raw markdown dataset folder -> corpus files (documents, units, edges)")
    ing.add_argument("--dataset", required=True, help="dataset folder: docs/ (+ dataset.yaml, site files)")
    ing.add_argument("--out", default=None, help="output folder (default: output/<run_id>/corpus from --config)")
    ing.set_defaults(handler=_ingest, needs_config=False)
    par = sub.add_parser("parity-check", help="compare an ingest output with a reference corpus (e.g. v0.2)")
    par.add_argument("--corpus", required=True, help="ingest output folder")
    par.add_argument("--against", required=True, help="reference folder with documents/units/edges.jsonl")
    par.set_defaults(handler=_parity_check, needs_config=False)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="depgraph", description="document dependency graph pilot")
    p.add_argument("--config", help=f"YAML config (or set {ENV_VAR})")
    p.add_argument("--debug", action="store_true", help="on an error, show the full traceback")
    p.add_argument("--verbose", action="store_true", help="debug log on stderr: one line per LLM call, files written")
    sub = p.add_subparsers(dest="stage", required=True)
    _add_stage_parsers(sub)
    _add_model_check_parsers(sub)
    _add_corpus_parsers(sub)
    return p


# ---------------------------------------------------------------- entry point


def _run(args: argparse.Namespace) -> int:
    if not args.needs_config:
        return int(args.handler(args))
    return int(args.handler(args, load_config(args.config)))


def main(argv: list[str] | None = None) -> int:
    """Run one command. Every DepgraphError / LLMError ends here as a message on stderr and an exit code."""
    from depgraph.errors import DepgraphError
    from depgraph.infra.llm import LLMError

    # Windows consoles default to cp1252; reports contain Thai and symbols such as ×
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    try:
        return _run(args)
    except DepgraphError as e:
        if args.debug:
            raise
        print(e, file=sys.stderr)
        return e.exit_code
    except LLMError as e:
        if args.debug:
            raise
        # an unreachable or misconfigured LLM server is a setup problem: a clear message, no traceback
        print(f"LLM error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""Command line: `depgraph --config config/dev.yaml <stage>`. Stages run one at a time."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from depgraph.core.config import ENV_VAR, UPLOAD_JOB_ENV, UPLOAD_LOCK, Config, load_config


def _print_summary(stats: dict) -> None:
    keep = {k: v for k, v in stats.items() if k not in ("environment", "scope")}
    print(json.dumps(keep, indent=2, ensure_ascii=False))  # whole, so stdout stays valid JSON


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


def _ingest(args: argparse.Namespace) -> int:
    from depgraph.ingest import run_ingest

    out = Path(args.out) if args.out else load_config(args.config).layout.corpus
    _print_summary(run_ingest(Path(args.dataset), out))
    return 0


def _check_llm(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.clients.envcheck import check_llm

    res = check_llm(cfg)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if not res.get("ok"):
        print(f"LLM check failed: {res.get('error', 'see output')}", file=sys.stderr)
        return 2
    return 0


def _check_embedding(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.clients.envcheck import check_embedding

    res = check_embedding(cfg)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 2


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


def _cache_clean(args: argparse.Namespace, cfg: Config) -> int:
    from collections import Counter

    from depgraph.clients.llm import bad_rows, delete_rows

    path = cfg.paths.cache / "llm.sqlite"
    wrong_shape: list[str] = []  # call ids a stopped G3 / G4 of this run counted as parse errors
    for name in ("g3_depends_within", "g4_depends_cross"):
        try:
            stats = json.loads(cfg.layout.stats(name).read_text(encoding="utf-8"))
            wrong_shape += stats.get("parse_error_call_ids", [])
        except (OSError, ValueError, AttributeError):
            pass
    rows = bad_rows(path, args.prompt_version, args.model, wrong_shape)
    groups = Counter((r[1], r[2], r[3]) for r in rows)
    if args.yes and rows:
        delete_rows(path, [r[0] for r in rows])
    print(json.dumps({"cache": str(path), "rows": len(rows), "deleted": bool(args.yes and rows),
                      "by": [{"prompt_version": p, "model": m, "why": w, "rows": n}
                             for (p, m, w), n in sorted(groups.items())]}, indent=2, ensure_ascii=False))  # fmt: skip
    if rows and not args.yes:
        print("listed only; add --yes to delete these rows (the next run asks the LLM again)", file=sys.stderr)
    return 0


def _depends_compare(args: argparse.Namespace, cfg: Config) -> int:
    from depgraph.pipeline.depends_compare import run_compare

    out = Path(args.out) if args.out else None
    _print_summary(run_compare(cfg, Path(args.judgements), args.sample, args.seed, out, args.dry_run))  # incl. "pass"
    return 0


# ---------------------------------------------------------------- parser
# set_defaults(handler=..., needs_config=...): with needs_config the handler gets (args, cfg), else (args).


def _add_stage_parsers(sub: argparse._SubParsersAction) -> None:
    g0 = sub.add_parser("g0", help="ingest dataset.root into the run's corpus, statistics, environment checks")
    g0.add_argument("--no-env", action="store_true", help="skip LLM server / tokenizer / Neo4j checks")
    g1 = sub.add_parser("g1", help="structural nodes and edges (CONTAINS, REFERENCES)")
    g1.add_argument("--force", action="store_true", help="rebuild even if outputs match the inputs")
    g2 = sub.add_parser("g2", help="section embeddings and RELATED edges")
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
    emb = sub.add_parser(
        "check-embedding", help="embed one sentence with the configured embedding model; exit 0 ok, 2 not ok"
    )
    g5 = sub.add_parser("g5", help="load this run into Neo4j (credentials from .env) and run the checks")
    cc = sub.add_parser(
        "cache-clean", help="list (or --yes: delete) cached LLM answers that did not parse or were cut at max_tokens"
    )
    cc.add_argument("--prompt-version", help="only rows of this prompt version (as stored, e.g. name@hash)")
    cc.add_argument("--model", help="only rows of this model")
    cc.add_argument("--yes", action="store_true", help="delete the rows; without it they are only listed")
    dc = sub.add_parser(
        "depends-compare",
        help="experiment: grouped DEPENDS judge against existing per-pair judgements (LLM; --dry-run sends nothing)",
    )
    dc.add_argument("--judgements", required=True, help="per-pair judgements (depends_within_judgements.jsonl format)")
    dc.add_argument("--sample", type=int, default=150, help="A sections per half: with an edge / without (150)")
    dc.add_argument("--seed", type=int, default=None, help="sampling seed (default: the config's seed)")
    dc.add_argument("--out", default=None, help="report folder (default: output/<run_id>/review/depends_compare)")
    dc.add_argument("--dry-run", action="store_true", help="print the planned calls and estimated tokens only")
    stages = (
        (g0, _g0), (g1, _g1), (g2, _g2), (g3, _g3), (g4, _g4), (llm, _check_llm), (emb, _check_embedding), (g5, _g5),
        (cc, _cache_clean), (dc, _depends_compare),
    )  # fmt: skip
    for parser, handler in stages:
        parser.set_defaults(handler=handler, needs_config=True)


def _add_corpus_parsers(sub: argparse._SubParsersAction) -> None:
    ing = sub.add_parser("ingest", help="raw markdown dataset folder -> corpus files (documents, units, edges)")
    ing.add_argument("--dataset", required=True, help="dataset folder: docs/ (+ dataset.yaml, site files)")
    ing.add_argument("--out", default=None, help="output folder (default: output/<run_id>/corpus from --config)")
    ing.set_defaults(handler=_ingest, needs_config=False)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="depgraph", description="document dependency graph")
    p.add_argument("--config", help=f"YAML config (or set {ENV_VAR})")
    p.add_argument("--debug", action="store_true", help="on an error, show the full traceback")
    p.add_argument("--verbose", action="store_true", help="debug log on stderr: one line per LLM call, files written")
    sub = p.add_subparsers(dest="stage", required=True)
    _add_stage_parsers(sub)
    _add_corpus_parsers(sub)
    return p


# ---------------------------------------------------------------- entry point


def _warn_if_upload_running(cfg: Config) -> None:
    """A stage run by hand while an upload job holds the dataset's lock may race it: warn, do not stop."""
    import os

    lock = cfg.dataset.root.joinpath(*UPLOAD_LOCK)
    if lock.exists() and not os.environ.get(UPLOAD_JOB_ENV):
        print(
            f"warning: an upload job holds {lock}; running a stage by hand now may race it "
            "(see `depgraph-upload state`)",
            file=sys.stderr,
        )


def _run(args: argparse.Namespace) -> int:
    if not args.needs_config:
        return int(args.handler(args))
    cfg = load_config(args.config)
    _warn_if_upload_running(cfg)
    return int(args.handler(args, cfg))


def main(argv: list[str] | None = None) -> int:
    """Run one command. Every DepgraphError / LLMError ends here as a message on stderr and an exit code."""
    from depgraph.core.errors import DepgraphError, LLMError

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

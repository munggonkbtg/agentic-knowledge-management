"""Command line for the pilot evaluation (experiments/impact/pilot.py, pilot_score.py, classify.py).

    PILOT=../agentic-knowledge-management/output/exp-impact-01-g4pilot30      # pilot_pages*.txt, pilot_events.jsonl

    # the whole pilot run: upload each event into a scratch copy, affected units, classification, scores
    python experiments/run_pilot.py run --config config/exp_impact.yaml --pilot $PILOT --split dev \
        --depends-file <G4 or G3 output> --depends-model <LLM> --out experiments/impact/results/<name>

    # the same with no LLM call and no DEPENDS
    python experiments/run_pilot.py run ... --no-classifier --edge-types REFERENCES,RELATED --out <folder>

    # BM25, embed and RRF on the pilot pages, same events, same scorer
    python experiments/run_pilot.py baselines --config config/exp_impact.yaml --pilot $PILOT --split dev --out <folder>

    # one table from several results files
    python experiments/run_pilot.py score --config ... --pilot $PILOT --split dev \
        --results graph=<folder>/results.jsonl bm25=<folder>/bm25-diff.jsonl --out <folder>

    # one document: the ranked affected units as JSON
    python experiments/run_pilot.py affected --config ... --pilot $PILOT --event <event_id>

`run` can be stopped and started again with the same settings: events already in results.jsonl are skipped. Its
`run.json` records the commit, settings, seed and models; `config.yaml` is the config used. The base run
(`output/<run_id>/`) and the dataset are only read. Tune on dev; `--split test` only with settings fixed on dev.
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

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]  # experiments/ is not installed; src/ of this checkout first

from depgraph.core.config import Config, load_config  # noqa: E402
from depgraph.core.errors import DepgraphError  # noqa: E402
from depgraph.core.files import read_jsonl  # noqa: E402
from depgraph.core.runrecord import REPO, file_sha256, git_commit, rel_path  # noqa: E402
from depgraph.graph.related import criteria  # noqa: E402
from impact import pilot_score  # noqa: E402
from impact.graph import KINDS  # noqa: E402
from impact.pilot import ID_PREFIX, KB_PREFIX, affected_units, doc_id_of, load_pilot, scratch_upload  # noqa: E402

BASELINE_TOP = 20


def _names(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="run_pilot", description="pilot evaluation: affected units and classification")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(name: str, help_: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_)
        p.add_argument("--config", type=Path, required=True, help="base run config (G0-G2 done)")
        p.add_argument("--pilot", type=Path, required=True, help="folder with pilot_pages*.txt and pilot_events.jsonl")
        p.add_argument("--split", choices=("dev", "test"), default="dev")
        return p

    def graph(p: argparse.ArgumentParser) -> None:
        p.add_argument("--edge-types", type=_names, default=list(KINDS), help=f"comma list of {','.join(KINDS)}")
        p.add_argument("--depth", type=int, default=2, help="edges followed from a changed section")
        p.add_argument("--decay", type=float, default=0.5, help="score factor per edge")
        p.add_argument("--related-criterion", help="RELATED rule (default: related.load_criterion of the config)")
        p.add_argument(
            "--depends-file", type=Path, nargs="+", default=[], help="DEPENDS edges or judgements (G3 / G4 output)"
        )
        p.add_argument(
            "--pilot-graph", type=Path, help="folder with the pilot pages' edges_structural.jsonl / edges_related.jsonl"
        )
        p.add_argument(
            "--tie-break", choices=("id", "bm25"), default="bm25",
            help="order of sections at the same distance: BM25 on the changed lines (then id), or id alone",
        )  # fmt: skip
        p.add_argument("--work", type=Path, help="scratch folder, removed after each event (default: <out>/_work)")

    run = common("run", "every event of the split: upload, affected units, classification, scores")
    graph(run)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--depends-model", help="the LLM that judged --depends-file (its rows do not name it)")
    run.add_argument("--no-classifier", action="store_true", help="no LLM call: affected units only")
    run.add_argument("--top-units", type=int, default=10, help="affected units shown to the classifier")
    run.add_argument(
        "--classifier-max-tokens", type=int, default=4096, help="the classifier's answer limit (not llm.max_tokens)"
    )
    run.add_argument("--limit", type=int, help="stop after this many new events (the run can be continued)")

    aff = common("affected", "one event's document: ranked affected units as JSON")
    graph(aff)
    aff.add_argument("--event", required=True, help="event_id from pilot_events.jsonl")

    base = common("baselines", "BM25, embed and RRF on the pilot pages, scored like `run`")
    base.add_argument("--out", type=Path, required=True)
    base.add_argument("--methods", type=_names, default=["bm25", "embed", "rrf"])
    base.add_argument("--queries", type=_names, default=["full", "diff"])
    base.add_argument("--top", type=int, default=BASELINE_TOP, help="units kept per event")

    score = common("score", "scores and one table from results files")
    score.add_argument("--results", nargs="+", required=True, metavar="NAME=FILE")
    score.add_argument("--out", type=Path, required=True)
    return ap


def _incoming(cfg: Config) -> Path:
    return cfg.dataset.root / "eval" / "incoming_documents"


def _related_rule(cfg: Config, name: str | None) -> tuple[str, Any]:
    rules = criteria(cfg.related.thresholds, cfg.related.top_k)
    name = name or cfg.related.load_criterion
    if name not in rules:
        raise SystemExit(f"RELATED criterion {name!r} is not one of {sorted(rules)}")
    return name, rules[name]


def _check_graph_args(a: argparse.Namespace) -> None:
    if bad := set(a.edge_types) - set(KINDS):
        raise SystemExit(f"unknown --edge-types {sorted(bad)}; choose from {KINDS}")
    for path in a.depends_file:
        if not path.is_file():
            raise SystemExit(f"--depends-file {path} not found")
    if a.pilot_graph is not None and not (a.pilot_graph / "edges_structural.jsonl").is_file():
        raise SystemExit(f"--pilot-graph {a.pilot_graph} has no edges_structural.jsonl")


def process_event(
    cfg: Config, a: argparse.Namespace, event: dict[str, Any], pages: frozenset[str], work: Path, rule: Any,
    tie_of: Callable[[dict[str, Any]], dict[str, float]] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:  # fmt: skip
    """Upload one event into a scratch copy and list what it affects. Returns (results line, text by section id of
    the scratch run); removes the scratch copy."""
    t0 = time.perf_counter()
    try:
        diff, scratch, g2 = scratch_upload(cfg, event, work)
        seeds = [*diff.sections_added, *diff.sections_changed]
        ranked, used = affected_units(
            seeds, scratch.layout, rule, a.edge_types, a.depth, a.decay, a.depends_file, pages,
            doc_id_of(event["document_path_in_kb"]), a.pilot_graph, tie_of(event) if tie_of else None,
        )  # fmt: skip
        wanted = {s for s, _ in ranked}
        texts = {n["node_id"]: n["text"] or "" for n in read_jsonl(scratch.layout.nodes) if n["node_id"] in wanted}
    finally:
        shutil.rmtree(work, ignore_errors=True)  # the reset: the base run and the dataset were never written
    line = {
        "event_id": event["event_id"],
        "split": event["split"],
        "upload_as": event["upload_as"],
        "document_path_in_kb": event["document_path_in_kb"],
        "diff": {k: len(v) for k, v in diff.model_dump().items() if v},
        "seeds": seeds,
        "affected": [{"unit_id": s, "score": v} for s, v in ranked],
        "edges": used["edges"],
        "depends_files": used["depends_files"],
        "embedding": g2,
        "seconds": round(time.perf_counter() - t0, 1),
    }
    return line, texts


def bm25_tie(cfg: Config) -> Callable[[dict[str, Any]], dict[str, float]]:
    """event -> BM25 score of every section of the base corpus for the event's changed lines (the `diff` query of
    the baselines: lines of the document that the page it replaces does not have; the whole document for a new
    page)."""
    from impact.bm25 import BM25
    from impact.harness import KnowledgeBase, changed_lines, strip_front_matter

    index = BM25(KnowledgeBase.load(cfg.layout.corpus).text)

    def scores(event: dict[str, Any]) -> dict[str, float]:
        full = strip_front_matter(event["document"].read_text(encoding="utf-8"))
        old = cfg.dataset.root / "docs" / event["document_path_in_kb"][len(KB_PREFIX) :]
        if old.is_file():
            full = changed_lines(full, strip_front_matter(old.read_text(encoding="utf-8"))) or full
        return index.scores(full)

    return scores


def run_events(
    events: Sequence[dict[str, Any]],
    out: Path,
    settings: dict[str, Any],
    process: Callable[[dict[str, Any]], dict[str, Any]],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """The resumable loop: `run.json` holds `settings` (a second start with other settings stops), each event's
    line is appended to results.jsonl as soon as it is done, and events already there are skipped. Returns every
    line of results.jsonl."""
    out.mkdir(parents=True, exist_ok=True)
    record, results = out / "run.json", out / "results.jsonl"
    if record.exists():
        old = json.loads(record.read_text(encoding="utf-8"))["settings"]
        differ = sorted(k for k in old.keys() | settings.keys() if old.get(k) != settings.get(k))
        if differ:
            raise SystemExit(f"{rel_path(out)} was started with other settings ({', '.join(differ)}); use a new --out")
    else:
        started = {"settings": settings, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "command": sys.argv[1:]}
        record.write_text(json.dumps(started, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    done = {r["event_id"] for r in read_jsonl(results)} if results.exists() else set()
    todo = [e for e in events if e["event_id"] not in done][:limit]
    for i, e in enumerate(todo, 1):
        line = process(e)
        with results.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        print(f"[pilot] {i}/{len(todo)} {e['event_id']}: {len(line['affected'])} units", file=sys.stderr)
    return read_jsonl(results) if results.exists() else []


def write_scores(
    cfg: Config, events: Sequence[dict[str, Any]], named: dict[str, list[dict[str, Any]]], out: Path
) -> str:
    """scores.json and scores.md for the named results (name -> results lines); returns the markdown."""
    units = {u["unit_id"]: u for u in read_jsonl(cfg.layout.corpus / "units.jsonl")}
    by_id = {e["event_id"]: e for e in events}
    summaries, rows_out = {}, {}
    for name, lines in named.items():
        got = {r["event_id"]: r for r in lines}
        missing = sorted(set(by_id) - set(got))
        if missing:
            print(f"warning: {name}: {len(missing)} events have no result and are not scored", file=sys.stderr)
        rows = [pilot_score.score_event(by_id[i], got[i], units) for i in sorted(by_id) if i in got]
        summaries[name], rows_out[name] = pilot_score.summarise_all(rows, cfg.seed), rows
    out.mkdir(parents=True, exist_ok=True)
    doc = {"code_commit": git_commit(REPO), "seed": cfg.seed, "summary": summaries, "events": rows_out}
    (out / "scores.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = pilot_score.markdown(summaries)
    (out / "scores.md").write_text(text, encoding="utf-8")
    return text


def cmd_run(a: argparse.Namespace) -> int:
    _check_graph_args(a)
    cfg = load_config(a.config)
    pages, events = load_pilot(a.pilot, _incoming(cfg), a.split)
    rule_name, rule = _related_rule(cfg, a.related_criterion)
    if "DEPENDS" in a.edge_types and not a.depends_file:
        print("note: no --depends-file, so DEPENDS has no edges in this run", file=sys.stderr)
    if bool(a.depends_file) != (a.depends_model is not None):
        raise SystemExit("--depends-file and --depends-model go together")
    if not a.no_classifier and (a.pilot / "g4.running").exists():
        raise SystemExit(f"{a.pilot / 'g4.running'} exists: G4 is using the LLM server; no classifier until it is gone")
    settings: dict[str, Any] = {
        "code_commit": git_commit(REPO),
        "config": rel_path(cfg.config_file),
        "config_sha256": file_sha256(cfg.config_file),
        "run_id": cfg.run_id,
        "seed": cfg.seed,
        "split": a.split,
        "pilot_events_sha256": file_sha256(a.pilot / "pilot_events.jsonl"),
        "pilot_pages": len(pages),
        "dataset_commit": git_commit(cfg.dataset.root),
        "edge_types": a.edge_types,
        "depth": a.depth,
        "decay": a.decay,
        "related_criterion": rule_name,
        "depends_files_sha256": [file_sha256(p) for p in a.depends_file],
        "pilot_graph_sha256": {
            n: file_sha256(a.pilot_graph / n) for n in ("edges_structural.jsonl", "edges_related.jsonl")
        }
        if a.pilot_graph
        else None,
        "tie_break": a.tie_break,
        "depends_model": a.depends_model,
        "embedding_model": f"{cfg.embedding.model}@{cfg.embedding.revision}",
        "classifier": not a.no_classifier,
    }
    client = prompt = None
    if not a.no_classifier:  # the only place an LLM client is built
        from depgraph.clients.llm import load_prompt
        from impact import classify

        prompt = load_prompt(cfg.paths.prompts, classify.PROMPT)
        client = classify.make_client(cfg, max_tokens=a.classifier_max_tokens)
        settings |= {"llm_model": cfg.llm.model, "llm_revision": cfg.llm.revision, "temperature": cfg.llm.temperature,
                     "prompt_version": prompt.version, "top_units": a.top_units,
                     "classifier_max_tokens": a.classifier_max_tokens}  # fmt: skip
    work = a.work or a.out / "_work"
    tie_of = bm25_tie(cfg) if a.tie_break == "bm25" else None

    def process(event: dict[str, Any]) -> dict[str, Any]:
        line, texts = process_event(cfg, a, event, pages, work, rule, tie_of)
        if client is not None and prompt is not None:
            top = [(x["unit_id"], texts[x["unit_id"]]) for x in line["affected"][: a.top_units]]
            document = event["document"].read_text(encoding="utf-8")
            line |= classify.classify(client, prompt, document, event["upload_as"], top)
            if line["failure"]:
                print(f"[pilot] {event['event_id']}: classifier {line['failure']}: {line['error']}", file=sys.stderr)
        return line

    a.out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cfg.config_file, a.out / "config.yaml")
    try:
        lines = run_events(events, a.out, settings, process, a.limit)
    finally:
        if client is not None:
            client.close()
    print(write_scores(cfg, events, {"graph": lines}, a.out))
    if not a.no_classifier:
        usage = classify.usage_report(lines)
        (a.out / "classifier.json").write_text(json.dumps(usage, indent=2) + "\n", encoding="utf-8")
        print("classifier: " + json.dumps(usage, indent=1))
    return 0


def cmd_affected(a: argparse.Namespace) -> int:
    import tempfile

    _check_graph_args(a)
    cfg = load_config(a.config)
    pages, events = load_pilot(a.pilot, _incoming(cfg), None)
    event = next((e for e in events if e["event_id"] == a.event), None)
    if event is None:
        raise SystemExit(f"event {a.event!r} is not in {a.pilot / 'pilot_events.jsonl'}")
    if event["split"] != a.split:
        raise SystemExit(f"event {a.event} is in split {event['split']}; say --split {event['split']} to run it")
    work = a.work or Path(tempfile.mkdtemp(prefix="pilot-")) / "work"
    tie_of = bm25_tie(cfg) if a.tie_break == "bm25" else None
    line, _ = process_event(cfg, a, event, pages, work, _related_rule(cfg, a.related_criterion)[1], tie_of)
    print(json.dumps(line, ensure_ascii=False, indent=1))
    return 0


def cmd_baselines(a: argparse.Namespace) -> int:
    """BM25 / embed / RRF over the base corpus's sections of the pilot pages (never the destination page): the
    `top` best per event, in the results format of `run`, one file per method and query."""
    import run_impact
    from impact.audit_events import load_events
    from impact.harness import KnowledgeBase, build_cases, rank

    cfg = load_config(a.config)
    pages, events = load_pilot(a.pilot, _incoming(cfg), a.split)
    wanted = {e["event_id"] for e in events}
    kb = KnowledgeBase.load(cfg.layout.corpus)
    listed = [e for e in load_events(_incoming(cfg), a.split, KB_PREFIX, ID_PREFIX) if e.event_id in wanted]
    cases = build_cases(kb, listed, cfg.dataset.root / "docs", ID_PREFIX)
    queries = [c.queries[q] for c in cases for q in a.queries]
    skipped: str | None = None

    def args_for(methods: list[str]) -> argparse.Namespace:  # the parser's defaults: build_methods reads many
        return run_impact.build_parser().parse_args(["--config", str(a.config), "--methods", ",".join(methods)])

    try:
        methods, info = run_impact.build_methods(args_for(a.methods), kb, queries)
    # the local embedding model or G2's vectors are not usable: BM25 alone, and say so. A code error is raised
    except (DepgraphError, OSError, ImportError, RuntimeError) as e:
        if a.methods == ["bm25"]:
            raise
        skipped = f"{type(e).__name__}: {e}"
        print(f"embed and rrf skipped ({skipped})", file=sys.stderr)
        methods, info = run_impact.build_methods(args_for(["bm25"]), kb, queries)
    named: dict[str, list[dict[str, Any]]] = {}
    a.out.mkdir(parents=True, exist_ok=True)
    for name, method in methods.items():
        for q in a.queries:
            lines = []
            for c in cases:
                cands = [s for s in c.candidates if kb.doc_of[s] in pages]
                scores = method(c.queries[q], cands)
                top = rank(scores, cands)[: a.top]
                lines.append({"event_id": c.event.event_id,
                              "affected": [{"unit_id": s, "score": round(scores[s], 6)} for s in top]})  # fmt: skip
            named[f"{name}/{q}"] = lines
            with (a.out / f"{name}-{q}.jsonl").open("w", encoding="utf-8", newline="\n") as f:
                f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
    record = {"code_commit": git_commit(REPO), "config": rel_path(cfg.config_file), "seed": cfg.seed,
              "split": a.split, "top": a.top, "methods": info, "skipped": skipped, "command": sys.argv[1:]}  # fmt: skip
    (a.out / "baselines.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(write_scores(cfg, events, named, a.out))
    return 0


def cmd_score(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    _, events = load_pilot(a.pilot, _incoming(cfg), a.split)
    named = {}
    for item in a.results:
        name, _, path = item.partition("=")
        if not path:
            raise SystemExit(f"--results takes NAME=FILE, got {item!r}")
        named[name] = read_jsonl(Path(path))
    print(write_scores(cfg, events, named, a.out))
    return 0


COMMANDS = {"run": cmd_run, "affected": cmd_affected, "baselines": cmd_baselines, "score": cmd_score}


def main(argv: Sequence[str] | None = None) -> int:
    from depgraph.core.errors import DepgraphError

    a = build_parser().parse_args(argv)
    try:
        return COMMANDS[a.command](a)
    except DepgraphError as e:  # a STOP message, not a traceback
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    raise SystemExit(main())

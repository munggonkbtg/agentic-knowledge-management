"""Command line: `depgraph-upload --config config/data.yaml <command>` (docs/upload_plan.md 4.5, 4.6).

    init                                    version 1 of every document in the run's corpus (once)
    add FILE... --as TYPE (--dest PATH [--base N] | --dir FOLDER) [--job ID] [--note TEXT]
                                            stage files in a new job (or --job) with their settings;
                                            --base: the version an update was edited from
    override JOB FILE_ID --reason TEXT      a person marks the scan's flags on a file as false alarms
    delete JOB PATH --reason TEXT [--replaced-by PATH]
                                            remove a document from docs/ when the job is committed
    plan JOB                                dry-run: what the commit would change
    commit JOB [--confirm TEXT]             preflight, then the upload round (g0, g1, g2, g5), synchronously;
                                            --confirm: why the plan's `reviews` are all right
    purge DOC_PATH VERSION --reason TEXT [--yes]
                                            remove one stored (not current) version everywhere; dry run without --yes
    status JOB | list [--limit N] | state   job, jobs (newest first), knowledge base state
    retry JOB | rollback JOB | cancel JOB
    depends                                 the DEPENDS round (g3, g4, g5) on the whole corpus; needs the LLM server
    decide JOB {load,rollback}              after G4's checkpoint stopped a DEPENDS round (exit code 4)

Output is JSON on stdout; messages go to stderr. Exit codes: 0 ok, 2 refused or a stage failed in a way a retry
may fix, 3 a stage check failed (a person decides: retry or rollback), 4 G4's checkpoint: `decide` the job.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from depgraph.core.config import ENV_VAR, load_config
from depgraph.core.errors import DepgraphError
from depgraph.upload.jobs import Job
from depgraph.upload.service import NeedsDecision, StageFailed, UploadService

TYPES = ("new_knowledge", "existing_knowledge_update")


def _print(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _job_view(job: Job, full: bool = False) -> dict[str, Any]:
    """The job as JSON; without `full`, the plan keeps its totals and one short line per file."""
    d = job.model_dump(mode="json")
    plan = d.get("plan")
    if full or not plan:
        return d
    keep = ("documents_new", "documents_updated", "sections", "newly_resolved_links", "newly_broken_links", "warnings",
            "reviews")  # fmt: skip
    per_file = ("dest_path", "detected_as", "unchanged", "in_scope", "links_resolved")
    d["plan"] = {k: plan[k] for k in keep} | {
        "files": [{k: f[k] for k in per_file} | {"links_unresolved": len(f["links_unresolved"])} for f in plan["files"]]
    }
    return d


def _add(svc: UploadService, args: argparse.Namespace) -> int:
    paths = [Path(p) for p in args.files]
    if args.dest and len(paths) != 1:
        raise DepgraphError("--dest names one file; use --dir for several")
    if args.base is not None and not args.dest:
        raise DepgraphError("--base is the version of one page; use it with --dest")
    if not args.dest and args.dir is None:
        raise DepgraphError("say where each file goes in docs/: --dest PATH (one file) or --dir FOLDER")
    job = svc.job(args.job) if args.job else svc.create()
    for p in paths:
        f = svc.add_file(job.job_id, p.name, p.read_bytes())
        dest = args.dest or (f"{args.dir.strip('/')}/{f.filename}" if args.dir.strip("/") else f.filename)
        svc.update_file(job.job_id, f.file_id, upload_as=args.upload_as, dest_path=dest, note=args.note,
                        base_version=args.base)  # fmt: skip
    _print(_job_view(svc.job(job.job_id)))
    return 0


def _commit(svc: UploadService, args: argparse.Namespace) -> int:
    job = svc.commit(args.job, args.confirm)
    print(f"job {job.job_id}: running the upload round (g0, g1, g2, g5)...", file=sys.stderr)
    _print(_job_view(svc.run(job.job_id)))
    return 0


def _depends(svc: UploadService) -> int:
    job = svc.create_depends()
    print(f"job {job.job_id}: running the DEPENDS round (g3, g4, g5)...", file=sys.stderr)
    _print(_job_view(svc.run(job.job_id)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="depgraph-upload", description="upload documents into the knowledge base")
    p.add_argument("--config", help=f"YAML config with upload.enabled (or set {ENV_VAR})")
    p.add_argument("--debug", action="store_true", help="on an error, show the full traceback")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="version 1 of every document in the run's corpus")
    add = sub.add_parser("add", help="stage files in a job")
    add.add_argument("files", nargs="+")
    add.add_argument("--as", dest="upload_as", required=True, choices=TYPES, help="what the files are")
    add.add_argument("--dest", help="path under docs/ (one file)")
    add.add_argument("--dir", help="folder under docs/; each file keeps its name ('' = docs/ itself)")
    add.add_argument("--job", help="add to this draft job instead of a new one")
    add.add_argument("--note")
    add.add_argument("--base", type=int, help="the version of the page this update was edited from")
    com = sub.add_parser("commit")
    com.add_argument("job")
    com.add_argument("--confirm", metavar="REASON", help="why the plan's `reviews` are all right")
    for name in ("plan", "status", "retry", "rollback", "cancel"):
        sub.add_parser(name).add_argument("job")
    ovr = sub.add_parser("override", help="mark the kinds the scan flagged in a file as false alarms")
    ovr.add_argument("job")
    ovr.add_argument("file_id")
    ovr.add_argument("--reason", required=True, help="why the flagged text is not a secret or personal data")
    dlt = sub.add_parser("delete", help="remove a document from docs/ when the job is committed (decision 117)")
    dlt.add_argument("job")
    dlt.add_argument("path", help="the document's path under docs/")
    dlt.add_argument("--reason", required=True)
    dlt.add_argument("--replaced-by", help="the page that takes its place (in docs/ after the job)")
    pur = sub.add_parser("purge", help="remove one stored version of a document everywhere (dry run by default)")
    pur.add_argument("doc_path")
    pur.add_argument("version", type=int)
    pur.add_argument("--reason", required=True)
    pur.add_argument("--yes", action="store_true", help="remove; without it, only list what would go")
    lst = sub.add_parser("list")
    lst.add_argument("--limit", type=int, default=20)
    sub.add_parser("state")
    sub.add_parser("depends", help="the DEPENDS round on the whole corpus (LLM server on)")
    dec = sub.add_parser("decide", help="load or roll back a DEPENDS round stopped by G4's checkpoint")
    dec.add_argument("job")
    dec.add_argument("choice", choices=("load", "rollback"))
    return p


def run(args: argparse.Namespace) -> int:
    svc = UploadService(load_config(args.config))
    if svc.recovered:
        print(f"jobs interrupted earlier, now failed: {', '.join(svc.recovered)}", file=sys.stderr)
    c = args.command
    if c == "init":
        _print(svc.init())
    elif c == "add":
        return _add(svc, args)
    elif c == "override":
        _print(svc.override_file(args.job, args.file_id, args.reason).model_dump(mode="json"))
    elif c == "delete":
        _print(_job_view(svc.add_delete(args.job, args.path, args.reason, args.replaced_by)))
    elif c == "purge":
        out = svc.purge(args.doc_path, args.version, args.reason, execute=args.yes)
        _print(_job_view(out) if isinstance(out, Job) else out.model_dump(mode="json"))
        if not args.yes:
            print("dry run: nothing was removed; add --yes to purge", file=sys.stderr)
    elif c == "plan":
        _print(_job_view(svc.plan(args.job)))
    elif c == "commit":
        return _commit(svc, args)
    elif c == "status":
        _print(_job_view(svc.job(args.job), full=True))
    elif c == "list":
        _print([{k: j.model_dump(mode="json")[k] for k in ("job_id", "kind", "status", "step", "created_at", "error")}
                for j in svc.jobs(args.limit)])  # fmt: skip
    elif c == "state":
        st = svc.state()
        _print({**st.model_dump(), "pending_sections": len(st.pending_sections)})
    elif c == "retry":
        _print(_job_view(svc.retry(args.job)))
    elif c == "rollback":
        _print(_job_view(svc.rollback(args.job)))
    elif c == "cancel":
        _print(_job_view(svc.cancel(args.job)))
    elif c == "depends":
        return _depends(svc)
    elif c == "decide":
        _print(_job_view(svc.decide(args.job, args.choice)))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except NeedsDecision as e:
        _print(_job_view(e.job))
        print(f"job {e.job.job_id} waits for a decision: {e.job.error}", file=sys.stderr)
        print(f"next: `depgraph-upload decide {e.job.job_id} load` or `... rollback`", file=sys.stderr)
        return 4
    except StageFailed as e:
        if args.debug:
            raise
        _print(_job_view(e.job))
        print(f"job {e.job.job_id} failed at {e.job.step}: {e.job.error}", file=sys.stderr)
        print("next: `depgraph-upload retry` or `depgraph-upload rollback`", file=sys.stderr)
        return 2 if e.job.retryable else 3
    except DepgraphError as e:
        if args.debug:
            raise
        print(e, file=sys.stderr)
        return e.exit_code
    except OSError as e:
        if args.debug:
            raise
        print(f"cannot read or write {e.filename or 'a file'} ({e.strerror or type(e).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

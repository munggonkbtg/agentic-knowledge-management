"""Command line for the phase-8 experiment (docs/upload_experiment_plan.md, experiments/upload_modes/README.md).

    uv run python experiments/run_upload_modes.py prepare --config config/exp_upload_modes.yaml \
        --source ../kms-dataset/kubernetes [--seed-cache cache]
    uv run python experiments/run_upload_modes.py run --config config/exp_upload_modes.yaml \
        --incoming ../kms-dataset/kubernetes/eval/incoming_documents --results experiments/upload_modes/results/<date> \
        [--mode independent|cumulative|both] [--stop-after 1]
    uv run python experiments/run_upload_modes.py report --config ... --results ...
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # experiments/ is not an installed package

from depgraph.core.config import load_config  # noqa: E402
from upload_modes.experiment import (  # noqa: E402
    Runner,
    cumulative_sequence,
    event_dicts,
    prepare,
    select_events,
    subprocess_stage,
    write_report,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run_upload_modes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="copy the dataset, build the base run g0-g4, snapshot it")
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--seed-cache", type=Path)
    r = sub.add_parser("run", help="run the events in mode A and B and measure")
    r.add_argument("--config", type=Path, required=True)
    r.add_argument("--incoming", type=Path, required=True)
    r.add_argument("--results", type=Path, required=True)
    r.add_argument("--split", default="dev")
    r.add_argument("--mode", choices=["independent", "cumulative", "both"], default="both")
    r.add_argument("--stop-after", type=int, help="stop after this many events per mode (the first-event check)")
    r.add_argument("--list", action="store_true", help="only list the selected events")
    q = sub.add_parser("report", help="write report.md from results.jsonl")
    q.add_argument("--config", type=Path, required=True)
    q.add_argument("--results", type=Path, required=True)
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.cmd == "prepare":
        print(json.dumps(prepare(cfg, args.source, subprocess_stage, args.seed_cache), indent=2))
        return 0
    runner = Runner(cfg)
    if args.cmd == "report":
        print(write_report(args.results, runner.base_stats()))
        return 0
    events = select_events(args.incoming, args.split, cfg.scope.include)
    if args.list:
        print(
            json.dumps(
                {"independent": event_dicts(events), "cumulative": event_dicts(cumulative_sequence(events))}, indent=2
            )
        )
        return 0
    modes = ["independent", "cumulative"] if args.mode == "both" else [args.mode]
    for mode in modes:
        seq = events if mode == "independent" else cumulative_sequence(events)
        runner.run(seq, mode, args.results, args.stop_after)
    print(write_report(args.results, runner.base_stats()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

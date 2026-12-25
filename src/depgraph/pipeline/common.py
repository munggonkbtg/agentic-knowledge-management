"""Helpers shared by the stages: loading the G1 nodes, progress lines and the stage stats files."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError
from depgraph.core.files import now_utc, read_jsonl, write_json
from depgraph.core.runrecord import provenance

log = logging.getLogger("depgraph")

PROGRESS_EVERY = 25  # calls between progress lines


MEASURED_DATA = "all values are counted from the data; nothing is estimated"
MEASURED_RUN = "all values are counted from this run; nothing is estimated"


def stats_header(cfg: Config, stage: str, measured: str, fingerprint: str | None = None) -> dict[str, Any]:
    """First keys of every stage's stats file: stage, run_id, created_at, [fingerprint,] measured, then where the
    result came from: code_commit, dataset_commit, labels_sha256, config_sha256."""
    head: dict[str, Any] = {"stage": stage, "run_id": cfg.run_id, "created_at": now_utc()}
    if fingerprint is not None:
        head["fingerprint"] = fingerprint
    head["measured"] = measured
    head.update(provenance(cfg))
    return head


def load_nodes(cfg: Config, error: type[DepgraphError] = DepgraphError) -> dict[str, dict[str, Any]]:
    """G1 nodes of this run by node_id (in file order, which is node_id order). Stops if G1 has not run."""
    path = cfg.layout.nodes
    if not path.exists():
        raise error("STOP: nodes.jsonl not found; run g1 first")
    return {n["node_id"]: n for n in read_jsonl(path)}


def sections_of(nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Section nodes sorted by node_id."""
    return sorted((n for n in nodes.values() if n["node_type"] == "Section"), key=lambda n: n["node_id"])


def progress(tag: str, k: int, n: int, t0: float, detail: str = "") -> None:
    """Log `[tag] k/n calls, <detail>Ns` every PROGRESS_EVERY calls and at the last one."""
    if k % PROGRESS_EVERY == 0 or k == n:
        log.info("[%s] %d/%d calls, %s%.0fs", tag, k, n, detail, time.perf_counter() - t0)


def keep_inputs_record(cfg: Config, name: str, stats: dict[str, Any]) -> None:
    """A stage that stopped keeps its earlier edge files: keep the record of the nodes.jsonl they were built
    from too, so G5 still refuses them once the section texts have changed."""
    try:
        old = json.loads(cfg.layout.stats(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(old, dict) and "inputs_sha256" in old:
        stats["inputs_sha256"] = old["inputs_sha256"]


def write_stage_stats(cfg: Config, name: str, run_name: str, stats: dict[str, Any]) -> None:
    """Write stats to output/<run_id>/stats/<name>.json and the run record runs/<run_id>/<run_name>.json."""
    write_json(cfg.layout.stats(name), stats)
    write_json(cfg.run_dir / f"{run_name}.json", stats)

"""G5: load the graph of one run into Neo4j (Aura) and check it.

- Credentials only from .env (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD); never logged or written.
- Python driver, or the HTTP Query API for an https:// NEO4J_URI; UNWIND in batches of
  `neo4j.batch_size` (500-1,000). No LOAD CSV.
- Every node and relationship carries `run_id`; before loading, only nodes/relationships of this run_id are deleted.
- RELATED: only edges passing `related.load_criterion` are loaded; all of them stay in edges_related.jsonl.
- The Neo4j version reported by the server is written to runs/<run_id>/config.json.

Nodes get label :DGNode plus :Document, :Section, :Passage (passages.jsonl, when G1 wrote it) or
:Version (versions.jsonl, when the dataset has versions).
Relationship types are the edge types. CONTAINS reaches both Sections and Passages, so its counts are also read
back by target label.
Outputs: stats/g5_neo4j.json, runs/<run_id>/stats_g5.json.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from depgraph.clients.neo4j_store import (
    EDGE_TYPES,
    INDEX,
    delete_run,
    edge_row,
    load_credentials,
    load_edges,
    node_row,
    open_driver,
    server_version,
)
from depgraph.clients.neo4j_store import load_nodes as load_node_rows
from depgraph.core.config import UPLOAD_JOB_ENV, Config, repo_root
from depgraph.core.errors import CheckFailed, SetupError
from depgraph.core.files import changed_files, read_jsonl
from depgraph.core.layout import RunLayout
from depgraph.core.runrecord import record_stage
from depgraph.graph.related import check_load_criterion, criteria
from depgraph.pipeline.common import load_nodes, stats_header, write_stage_stats


def edge_files(lay: RunLayout) -> dict[str, list[Path]]:
    """The run's files that hold each edge type, in schema order (G3 / G4 files may be missing)."""
    return {
        "CONTAINS": [lay.edges_structural, lay.edges_passage],  # Document/Section -> Section, Section -> Passage
        "REFERENCES": [lay.edges_structural],
        "RELATED": [lay.edges_related],
        "DEPENDS": [lay.edges_depends_within, lay.edges_depends_cross],
        "NEXT_PASSAGE": [lay.edges_passage],
        "HAS_VERSION": [lay.edges_version],
        "SUPERSEDES": [lay.edges_version],
    }


if tuple(edge_files(RunLayout(Path()))) != EDGE_TYPES:  # every schema edge type needs its source files
    raise RuntimeError(f"edge_files() does not match the schema edge types {EDGE_TYPES}")
BATCH_SIZE_RANGE = (500, 1000)


def select_edges(
    lay: RunLayout, load_criterion: str | None, thresholds: list[float], top_k: list[int]
) -> dict[str, list[dict]]:
    """Edges to load, per type, from the run's JSONL files (RELATED filtered by load_criterion)."""
    by_type: dict[str, list[dict]] = {t: [] for t in EDGE_TYPES}
    seen: set[str] = set()
    for etype, files in edge_files(lay).items():
        for path in files:
            if not path.exists():
                continue
            for e in read_jsonl(path):
                if e["edge_type"] != etype or e["edge_id"] in seen:
                    continue
                seen.add(e["edge_id"])
                by_type[etype].append(e)
    if load_criterion is None:
        by_type["RELATED"] = []
    else:
        rules = criteria(thresholds, top_k)
        problem = check_load_criterion(load_criterion, rules)
        if problem:
            raise SetupError(problem)
        rule = rules[load_criterion]
        by_type["RELATED"] = [e for e in by_type["RELATED"] if rule(e["attrs"])]
    return by_type


# ---------------------------------------------------------------- read-back checks (Cypher)

CHECKS = {
    "nodes_by_label": (
        "MATCH (n:DGNode {run_id: $run_id}) RETURN [l IN labels(n) WHERE l <> 'DGNode'][0] AS k, count(*) AS n"
    ),
    "edges_by_type": "MATCH ()-[r]->() WHERE r.run_id = $run_id RETURN type(r) AS k, count(*) AS n",
    "contains_cycles": (
        "MATCH p = (n:DGNode {run_id: $run_id})-[:CONTAINS*1..30]->(n) "
        "WHERE all(r IN relationships(p) WHERE r.run_id = $run_id) RETURN count(p) AS n"
    ),
    "sections_without_one_parent": (
        "MATCH (s:Section {run_id: $run_id}) "
        "OPTIONAL MATCH (p)-[c:CONTAINS {run_id: $run_id}]->(s) "
        "WITH s, count(c) AS parents WHERE parents <> 1 RETURN count(s) AS n"
    ),
    "passages_without_one_section_parent": (
        "MATCH (p:Passage {run_id: $run_id}) "
        "OPTIONAL MATCH (x)-[c:CONTAINS {run_id: $run_id}]->(p) "
        "WITH p, count(c) AS parents, count(CASE WHEN x:Section AND x.node_id = p.parent_id THEN 1 END) AS own "
        "WHERE parents <> 1 OR own <> 1 RETURN count(p) AS n"
    ),
    "next_passage_across_sections": (
        "MATCH (a)-[r:NEXT_PASSAGE {run_id: $run_id}]->(b) "
        "WHERE NOT a:Passage OR NOT b:Passage OR a.parent_id <> b.parent_id OR b.order <> a.order + 1 "
        "RETURN count(r) AS n"
    ),
    "has_version_wrong_endpoints": (
        "MATCH (a)-[r:HAS_VERSION {run_id: $run_id}]->(b) "
        "WHERE NOT a:Document OR NOT b:Version OR a.doc_id <> b.doc_id RETURN count(r) AS n"
    ),
    # every Version k > 1 supersedes exactly version k-1 of its own document, and version 1 supersedes nothing
    "supersedes_not_a_chain": (
        "MATCH (v:Version {run_id: $run_id}) "
        "OPTIONAL MATCH (v)-[r:SUPERSEDES {run_id: $run_id}]->(p) "
        "WITH v, count(r) AS out, "
        "count(CASE WHEN p:Version AND p.doc_id = v.doc_id AND p.order = v.order - 1 THEN 1 END) AS ok "
        "WHERE out <> CASE WHEN v.order = 1 THEN 0 ELSE 1 END OR ok <> out RETURN count(v) AS n"
    ),
    "depends_without_evidence": (
        "MATCH ()-[r:DEPENDS {run_id: $run_id}]->() "
        "WHERE r.evidence_source IS NULL OR r.evidence_target IS NULL "
        "OR trim(r.evidence_source) = '' OR trim(r.evidence_target) = '' "
        "RETURN count(r) AS n"
    ),
}

# CONTAINS counted by the target's label: Section targets come from the markdown, Passage targets from the chunker,
# and the two must never be read as one number
CONTAINS_BY_TARGET = (
    "MATCH ()-[r:CONTAINS {run_id: $run_id}]->(b:DGNode) "
    "RETURN [l IN labels(b) WHERE l <> 'DGNode'][0] AS k, count(r) AS n"
)
NODE_LABELS = ("Document", "Section", "Passage", "Version")
# only for a run with Version nodes: a run without a versions file has no Version at all
CURRENT_VERSION_CHECK = (
    "MATCH (d:Document {run_id: $run_id}) "
    "OPTIONAL MATCH (d)-[:HAS_VERSION {run_id: $run_id}]->(v:Version {run_id: $run_id}) WHERE v.is_current "
    "WITH d, count(v) AS current WHERE current <> 1 RETURN count(d) AS n"
)

EXAMPLE_TARGET = (
    "MATCH (x:Section {run_id: $run_id})-[:DEPENDS {run_id: $run_id}]->(s:Section {run_id: $run_id}) "
    "RETURN s.node_id AS id, count(x) AS n ORDER BY n DESC, id LIMIT 1"
)
EXAMPLE_DEPENDENTS = (
    "MATCH (s:Section {run_id: $run_id, node_id: $node_id}) "
    "OPTIONAL MATCH (d1:Section)-[:DEPENDS {run_id: $run_id}]->(s) "
    "WITH s, collect(DISTINCT d1.node_id) AS direct "
    "OPTIONAL MATCH (d2:Section)-[:DEPENDS {run_id: $run_id}]->(:Section)-[:DEPENDS {run_id: $run_id}]->(s) "
    "WHERE NOT d2.node_id IN direct AND d2 <> s "
    "RETURN direct, collect(DISTINCT d2.node_id) AS two_hop"
)


# ---------------------------------------------------------------- stage


def _single(session: Any, query: str, **params: Any) -> Any:
    record = session.run(query, **params).single()
    if record is None:
        raise SetupError(f"STOP: Neo4j returned no row for {query[:40]!r}...")
    return record


def _batch_size_and_credentials(cfg: Config) -> tuple[int, str, tuple[str, str]]:
    """neo4j.batch_size checked against BATCH_SIZE_RANGE, and (uri, auth) from .env; SetupError if either is wrong."""
    size = cfg.neo4j.batch_size
    lo, hi = BATCH_SIZE_RANGE
    if not lo <= size <= hi:
        raise SetupError(f"STOP: neo4j.batch_size {size} outside {lo}-{hi}")
    creds = load_credentials(repo_root(cfg.config_file) / ".env")
    if isinstance(creds, list):
        raise SetupError(f"STOP: {', '.join(creds)} not set in .env (see .env.example)")
    uri, auth = creds
    return size, uri, auth


def _verify_connectivity(drv: Any) -> None:
    from neo4j.exceptions import AuthError, ServiceUnavailable

    try:
        drv.verify_connectivity()
    except AuthError:
        raise SetupError(
            "STOP: Neo4j rejected NEO4J_USERNAME / NEO4J_PASSWORD from .env (Unauthorized). "
            "On Aura the username is 'neo4j' or the instance id; check the downloaded credentials "
            "file and that the instance is running."
        ) from None
    except ServiceUnavailable:
        raise SetupError("STOP: cannot reach NEO4J_URI (instance paused, wrong URI or no network).") from None


def _load(
    s: Any, run_id: str, nodes: list[dict[str, Any]], edges: dict[str, list[dict]], size: int
) -> tuple[dict[str, int], Counter[str], float]:
    """Index, delete this run_id, load nodes then edges. Returns (removed, edges created by type, load seconds)."""
    s.run(INDEX).consume()
    removed = delete_run(s, run_id)
    t_load = time.perf_counter()
    for label in NODE_LABELS:
        load_node_rows(s, label, [node_row(n) for n in nodes if n["node_type"] == label], size)
    created: Counter[str] = Counter()
    for etype in EDGE_TYPES:
        created[etype] = load_edges(s, etype, [edge_row(e) for e in edges[etype]], run_id, size)
    return removed, created, time.perf_counter() - t_load


def _read_back(
    s: Any, run_id: str, has_versions: bool = False
) -> tuple[dict[str, int], dict[str, int], dict[str, int], dict[str, int], dict[str, Any]]:
    """Counts by label, by type and of CONTAINS by target label, the CHECKS values and the example dependents
    query, read from Neo4j."""
    got_nodes = {r["k"]: r["n"] for r in s.run(CHECKS["nodes_by_label"], run_id=run_id)}
    got_edges = {r["k"]: r["n"] for r in s.run(CHECKS["edges_by_type"], run_id=run_id)}
    got_contains = {r["k"]: r["n"] for r in s.run(CONTAINS_BY_TARGET, run_id=run_id)}
    check_vals = {
        k: _single(s, q, run_id=run_id)["n"] for k, q in CHECKS.items() if k not in ("nodes_by_label", "edges_by_type")
    }
    if has_versions:
        check_vals["documents_without_one_current_version"] = _single(s, CURRENT_VERSION_CHECK, run_id=run_id)["n"]
    example: dict[str, Any] = {}
    top = s.run(EXAMPLE_TARGET, run_id=run_id).single()
    if top:
        r = _single(s, EXAMPLE_DEPENDENTS, run_id=run_id, node_id=top["id"])
        example = {
            "section": top["id"],
            "direct_dependents": sorted(r["direct"]),
            "two_hop_dependents": sorted(r["two_hop"]),
        }
    return got_nodes, got_edges, got_contains, check_vals, example


def _compare(
    nodes: list[dict[str, Any]],
    edges: dict[str, list[dict]],
    created: Counter[str],
    got: tuple[dict[str, int], dict[str, int], dict[str, int]],
    check_vals: dict[str, int],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """File counts vs created vs read back (`got`: by label, by type, CONTAINS by target label), and the checks
    verdict. Returns (counts, checks)."""
    got_nodes, got_edges, got_contains = got
    expected_nodes = Counter(n["node_type"] for n in nodes)
    label_of = {n["node_id"]: n["node_type"] for n in nodes}
    expected_contains = Counter(label_of.get(e["target"], "?") for e in edges["CONTAINS"])
    counts_match = {
        "nodes": {k: {"file": expected_nodes.get(k, 0), "neo4j": got_nodes.get(k, 0)} for k in NODE_LABELS},
        "edges": {t: {"file": len(edges[t]), "created": created[t], "neo4j": got_edges.get(t, 0)} for t in EDGE_TYPES},
        "contains_by_target": {
            k: {"file": expected_contains.get(k, 0), "neo4j": got_contains.get(k, 0)}
            for k in sorted(set(expected_contains) | set(got_contains))
        },
    }
    ok_counts = all(
        v["file"] == v["neo4j"] for part in ("nodes", "contains_by_target") for v in counts_match[part].values()
    ) and all(v["file"] == v["created"] == v["neo4j"] for v in counts_match["edges"].values())
    checks = {
        "counts_match_files": ok_counts,
        **{k: v for k, v in check_vals.items()},
        "passed": ok_counts and all(v == 0 for v in check_vals.values()),
    }
    return counts_match, checks


def check_depends_inputs(lay: RunLayout, node_ids: set[str]) -> None:
    """Exit 3 when G3 / G4 did not finish (their marker is left), the G2 / G3 / G4 edges point at nodes this run no
    longer has, or those stages ran on section texts that have changed since: G5 would load half a DEPENDS round,
    or edges made for other nodes or older text (QA-016). Checked
    before G5 deletes the loaded run, so a refusal keeps the previous graph."""
    for stage, path in (("g3", lay.edges_depends_within), ("g4", lay.edges_depends_cross), ("g2", lay.edges_related)):
        if stage != "g2" and lay.running(stage).exists():
            raise CheckFailed(
                f"STOP: {stage} started but did not finish ({lay.rel(lay.running(stage))} is left); run {stage} "
                "again before g5 (its previous edge file is kept as it was)"
            )
        if path.exists():
            gone = sum(1 for e in read_jsonl(path) if e["source"] not in node_ids or e["target"] not in node_ids)
            if gone:
                raise CheckFailed(
                    f"STOP: {gone} edges of {lay.rel(path)} ({stage}) point at nodes this run no longer has; the "
                    f"{stage} results belong to other nodes: run {stage} again before g5"
                )
            # an upload job prunes the stale DEPENDS on purpose after g2 and checks its files itself
            if not os.environ.get(UPLOAD_JOB_ENV) and built_from_other_nodes(lay, STAGE_STATS[stage]):
                raise CheckFailed(
                    f"STOP: {stage} ran on another {lay.rel(lay.nodes)} (the section texts changed since); run "
                    f"{stage} again before g5, or `depgraph-upload depends` for g3 / g4"
                )


STAGE_STATS = {"g2": "g2_related", "g3": "g3_depends_within", "g4": "g4_depends_cross"}


def built_from_other_nodes(lay: RunLayout, stats_name: str) -> bool:
    """True when the stage's stats record a nodes.jsonl that is not the current one. No record (no stats, or a
    stage that stopped and kept its earlier files) is no refusal: the node-id check still holds."""
    try:
        recorded = json.loads(lay.stats(stats_name).read_text(encoding="utf-8"))["inputs_sha256"]
    except (OSError, ValueError, KeyError):
        return False
    key = lay.rel(lay.nodes)
    return key in recorded and bool(changed_files(lay.root, {key: recorded[key]}))


def run_g5(cfg: Config) -> dict[str, Any]:
    nodes = list(load_nodes(cfg, error=SetupError).values())
    check_depends_inputs(cfg.layout, {n["node_id"] for n in nodes})
    if cfg.layout.passages.exists():  # a run from before Passage nodes (or with passage.enabled off) has none
        nodes += read_jsonl(cfg.layout.passages)
    has_versions = cfg.layout.versions.exists()  # G1 writes it only when the dataset has a versions file
    if has_versions:
        nodes += read_jsonl(cfg.layout.versions)
    rel = cfg.related
    edges = select_edges(cfg.layout, rel.load_criterion, rel.thresholds, rel.top_k)
    size, uri, auth = _batch_size_and_credentials(cfg)
    t0 = time.perf_counter()

    from neo4j.exceptions import DriverError, Neo4jError

    from depgraph.clients.neo4j_http import QueryApiError

    with open_driver(uri, auth) as drv:
        _verify_connectivity(drv)
        version = server_version(drv)
        with drv.session() as s:
            try:
                removed, created, load_s = _load(s, cfg.run_id, nodes, edges, size)
                got_nodes, got_edges, got_contains, check_vals, example = _read_back(s, cfg.run_id, has_versions)
            except DriverError as e:  # connection lost: exit 2, so an upload job may retry
                raise SetupError(
                    f"STOP: the Neo4j load was interrupted ({type(e).__name__}); run {cfg.run_id} may be missing or "
                    "half-loaded in Neo4j: run g5 again"
                ) from e
            except (Neo4jError, QueryApiError) as e:  # Neo4j refused a query: running again gives the same answer
                raise CheckFailed(
                    f"STOP: Neo4j refused the load ({e.code}); run {cfg.run_id} may be missing or half-loaded in Neo4j"
                ) from e

    counts_match, checks = _compare(nodes, edges, created, (got_nodes, got_edges, got_contains), check_vals)
    stats = {
        **stats_header(cfg, "G5", "counts read back from Neo4j after loading"),
        "neo4j": version,
        "batch_size": size,
        "related_load_criterion": rel.load_criterion,
        "removed_before_load": removed,
        "counts": counts_match,
        "checks": checks,
        "example_dependents_query": example,
        "load_seconds": round(load_s, 1),
        "wall_seconds": round(time.perf_counter() - t0, 1),
    }
    write_stage_stats(cfg, "g5_neo4j", "stats_g5", stats)
    record_stage(cfg, "g5", {"neo4j_server": version, "checks_passed": checks["passed"]})
    if not checks["passed"]:
        raise CheckFailed(f"STOP: Neo4j checks failed; see {cfg.layout.stats('g5_neo4j')}")
    return stats

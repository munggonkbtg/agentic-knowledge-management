"""C5 / C6: what G5 loads after G3 / G4 stopped half-way, and G5's delete-then-create under faults (fake driver)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from depgraph.clients import llm, neo4j_store
from depgraph.core.config import Config
from depgraph.core.errors import CheckFailed, DepgraphError, LLMError, SetupError
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.pipeline.g4_depends_cross import run_g4
from depgraph.pipeline.g5_neo4j import run_g5
from pipeline.test_g5_run import Graph, graph, write_run  # noqa: F401 - graph is a fixture

_ = graph


class Unreachable:
    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002
        raise httpx.ConnectError("connection refused", request=httpx.Request("POST", url))

    def close(self) -> None:
        pass


def _g4_fails_on_the_first_call(cfg: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: Unreachable())
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)  # no retry back-off in the test
    with pytest.raises(LLMError):
        run_g4(cfg)


def test_a_failed_g4_keeps_the_previous_cross_depends_file(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """Decision 104: before, G4 deleted the file before its first call and the last good result was gone."""
    write_run(cfg)
    before = cfg.layout.edges_depends_cross.read_bytes()
    _g4_fails_on_the_first_call(cfg, monkeypatch)
    assert cfg.layout.edges_depends_cross.read_bytes() == before and cfg.layout.running("g4").exists()


def test_g5_after_a_failed_g4_does_not_pass_silently(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """README: "run the stages in order". A G4 that failed (LLM down, exit 2) and a G5 run next. Correct: G5
    refuses, or its checks fail, or its stats say that cross-document DEPENDS are missing."""
    write_run(cfg)
    _g4_fails_on_the_first_call(cfg, monkeypatch)
    try:
        stats = run_g5(cfg)
    except DepgraphError:
        return
    assert not stats["checks"]["passed"] or "depends_cross" in str(stats).lower()


def test_g5_after_a_failed_g4_refuses_and_names_the_stage(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """Decision 104. Before, G5 loaded the graph without cross-document DEPENDS and every check passed."""
    write_run(cfg)
    _g4_fails_on_the_first_call(cfg, monkeypatch)
    with pytest.raises(CheckFailed, match="g4 started but did not finish") as e:
        run_g5(cfg)
    assert e.value.exit_code == 3 and graph.nodes == {}  # nothing was loaded


def test_g5_refuses_depends_edges_made_for_other_nodes(cfg: Config, graph: Graph):  # type: ignore[no-untyped-def]
    write_run(cfg)
    nodes = [n for n in read_jsonl(cfg.out_dir / "nodes.jsonl") if n["node_id"] != "d2#b"]  # a section went away
    write_jsonl(cfg.out_dir / "nodes.jsonl", nodes, None, "node_id")
    with pytest.raises(CheckFailed, match=r"edges_depends_cross.jsonl \(g4\) point at nodes"):
        run_g5(cfg)


def test_g5_refuses_related_edges_made_for_other_nodes_and_keeps_the_loaded_run(cfg: Config, graph: Graph):  # type: ignore[no-untyped-def]
    """g1 with a narrower scope, g2 skipped, g5: before, G5 deleted the loaded run and then failed its count check."""
    write_run(cfg)
    run_g5(cfg)
    loaded = sorted(k for k in graph.nodes if k[0] == "test-run")
    related = read_jsonl(cfg.layout.edges_related)
    related[0]["target"] = "gone#x"
    write_jsonl(cfg.layout.edges_related, related, None, "edge_id")
    with pytest.raises(CheckFailed, match=r"edges_related.jsonl \(g2\) point at nodes"):
        run_g5(cfg)
    assert loaded and sorted(k for k in graph.nodes if k[0] == "test-run") == loaded


# ---------------------------------------------------------------- C6: delete-then-create under faults


def test_g5_failing_after_the_delete_leaves_the_run_empty_in_neo4j(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    write_run(cfg)
    run_g5(cfg)
    loaded = len([k for k in graph.nodes if k[0] == "test-run"])
    real_run = graph.run

    def run(query: str, **p: Any) -> Any:
        if query in neo4j_store.LOAD_NODES.values():
            raise RuntimeError("connection lost")
        return real_run(query, **p)

    monkeypatch.setattr(graph, "run", run)
    with pytest.raises(Exception):  # noqa: B017
        run_g5(cfg)
    assert loaded > 0 and not [k for k in graph.nodes if k[0] == "test-run"]  # the viewer shows an empty run


def test_g5_with_a_duplicated_batch_fails_its_count_check(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """A lost acknowledgement makes the driver retry a committed batch: duplicates. audit_2026-12 says the count
    check then fails (exit 3) and a rerun repairs it. Confirmed for edges."""
    write_run(cfg)
    real_run = graph.run
    done = {"dup": False}

    def run(query: str, **p: Any) -> Any:
        res = real_run(query, **p)
        if "CREATE (a)-[e:DEPENDS]" in query and not done["dup"]:
            done["dup"] = True
            real_run(query, **p)  # the same batch again
        return res

    monkeypatch.setattr(graph, "run", run)
    with pytest.raises(DepgraphError):
        run_g5(cfg)
    monkeypatch.setattr(graph, "run", real_run)
    assert run_g5(cfg)["checks"]["passed"] is True  # a rerun deletes and reloads


def test_g5_never_touches_another_run(cfg: Config, graph: Graph):  # type: ignore[no-untyped-def]
    graph.nodes[("other-run", "d1")] = {"labels": {"Document"}, "props": {"run_id": "other-run"}}
    write_run(cfg)
    run_g5(cfg)
    run_g5(cfg)
    assert ("other-run", "d1") in graph.nodes


def test_g5_connection_lost_mid_load_is_a_clear_stop(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """Before, a driver error after the delete reached the user as a raw traceback, with no hint to run g5 again."""
    from neo4j.exceptions import ServiceUnavailable

    write_run(cfg)
    real_run = graph.run

    def run(query: str, **p: Any) -> Any:
        if query in neo4j_store.LOAD_NODES.values():
            raise ServiceUnavailable("connection lost")
        return real_run(query, **p)

    monkeypatch.setattr(graph, "run", run)
    with pytest.raises(SetupError, match="load was interrupted .*run g5 again") as e:
        run_g5(cfg)
    assert e.value.exit_code == 2  # retryable: an upload job's Retry runs g5 again


def test_g5_query_refused_mid_load_names_the_code_and_is_not_retryable(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    from depgraph.clients.neo4j_http import QueryApiError

    write_run(cfg)
    real_run = graph.run

    def run(query: str, **p: Any) -> Any:
        if query in neo4j_store.LOAD_NODES.values():
            raise QueryApiError("Neo.ClientError.Schema.ConstraintValidationFailed", "already exists")
        return real_run(query, **p)

    monkeypatch.setattr(graph, "run", run)
    with pytest.raises(CheckFailed, match=r"refused the load \(Neo\.ClientError\.Schema\.Constraint") as e:
        run_g5(cfg)
    assert e.value.exit_code == 3

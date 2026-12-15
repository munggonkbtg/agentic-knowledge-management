"""C5 / C6: what G5 loads after G3 / G4 stopped half-way, and G5's delete-then-create under faults (fake driver)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError, LLMError
from depgraph.g4_depends_cross import run_g4
from depgraph.g5_neo4j import run_g5
from depgraph.shared import llm, neo4j_store
from test_g5_run import Graph, graph, write_run  # noqa: F401 - graph is a fixture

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


def test_g4_removes_the_cross_depends_file_before_its_first_call(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    write_run(cfg)
    assert cfg.layout.edges_depends_cross.exists()
    _g4_fails_on_the_first_call(cfg, monkeypatch)
    assert not cfg.layout.edges_depends_cross.exists()  # the last good G4 result is gone


@pytest.mark.xfail(strict=True, reason="QA-016")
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


def test_g5_after_a_failed_g4_loads_a_graph_without_cross_depends_and_passes(cfg: Config, graph: Graph, monkeypatch):  # type: ignore[no-untyped-def]
    """Evidence for QA-016."""
    write_run(cfg)
    _g4_fails_on_the_first_call(cfg, monkeypatch)
    stats = run_g5(cfg)
    assert stats["checks"]["passed"] is True
    assert stats["counts"]["edges"]["DEPENDS"]["neo4j"] == 1  # only the within-document edge; the cross one is gone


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

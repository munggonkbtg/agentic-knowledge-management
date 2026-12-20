"""neo4j_store with fake sessions: no database is touched."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from depgraph.clients import neo4j_store
from depgraph.clients.neo4j_store import (
    DELETE_NODES,
    LOAD_NODES,
    NEO4J_KEYS,
    delete_run,
    load_credentials,
    load_edges,
    load_nodes,
    server_version,
)


class FakeResult:
    def __init__(self, n: int | None):
        self.n = n

    def single(self) -> dict[str, int] | None:
        return None if self.n is None else {"n": self.n}

    def consume(self) -> None:
        pass


class FakeTx:
    def __init__(self, session: FakeSession):
        self.session = session

    def run(self, query: str, **params: Any) -> FakeResult:
        self.session.queries.append((query, params))
        return FakeResult(self.session.counts.pop(0) if self.session.counts else 0)


class FakeSession:
    """Records every query; execute_write runs the unit of work once (the real driver may retry it)."""

    def __init__(self, counts: list[int | None] | None = None):
        self.counts = list(counts or [])
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.transactions = 0

    def execute_write(self, work: Any, *args: Any, **kwargs: Any) -> Any:
        self.transactions += 1
        return work(FakeTx(self), *args, **kwargs)


def test_delete_run_repeats_until_nothing_is_left():
    s = FakeSession(counts=[5000, 1200, 0])
    assert delete_run(s, "r1") == {"nodes": 6200}  # type: ignore[arg-type]
    assert [q for q, _ in s.queries] == [DELETE_NODES] * 3
    assert all(p == {"run_id": "r1", "limit": neo4j_store.DELETE_BATCH} for _, p in s.queries)


def test_count_query_without_a_row_is_an_error():
    with pytest.raises(RuntimeError, match="no row"):
        delete_run(FakeSession(counts=[None]), "r1")  # type: ignore[arg-type]


def test_loads_are_batched_one_transaction_each():
    s = FakeSession(counts=[0, 0, 0, 500, 500, 200])
    load_nodes(s, "Section", [{"node_id": str(i)} for i in range(1001)], 500)  # type: ignore[arg-type]
    assert s.transactions == 3 and {q for q, _ in s.queries} == {LOAD_NODES["Section"]}
    created = load_edges(s, "DEPENDS", [{"source": "a", "target": "b"}] * 1200, "r1", 500)  # type: ignore[arg-type]
    assert created == 1200 and s.transactions == 6
    assert [len(p["rows"]) for _, p in s.queries[3:]] == [500, 500, 200]
    assert all(p["run_id"] == "r1" for _, p in s.queries[3:])


def test_unknown_edge_type_is_refused_before_any_query():
    s = FakeSession()
    with pytest.raises(ValueError):
        load_edges(s, "DROP", [{"source": "a", "target": "b"}], "r1", 500)  # type: ignore[arg-type]
    assert s.queries == []


def test_credentials_come_from_the_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for k in NEO4J_KEYS:
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_text("NEO4J_URI=neo4j+s://example.invalid\nNEO4J_USERNAME=neo4j\n", encoding="utf-8")
    assert load_credentials(env) == ["NEO4J_PASSWORD"]
    env.write_text(env.read_text(encoding="utf-8") + "NEO4J_PASSWORD=test-only\n", encoding="utf-8")
    assert load_credentials(env) == ("neo4j+s://example.invalid", ("neo4j", "test-only"))
    assert not any(k in os.environ for k in NEO4J_KEYS)  # the file is read, the process environment left alone


def test_env_file_wins_over_the_shell_and_empty_means_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NEO4J_URI", "neo4j://shell")
    monkeypatch.setenv("NEO4J_USERNAME", "shell-user")
    monkeypatch.setenv("NEO4J_PASSWORD", "shell-pw")
    env = tmp_path / ".env"
    env.write_text("NEO4J_URI=neo4j+s://file\nNEO4J_PASSWORD=\n", encoding="utf-8")
    assert load_credentials(env) == ["NEO4J_PASSWORD"]  # an empty value in .env still overrides the shell
    env.write_text("NEO4J_URI=neo4j+s://file\n", encoding="utf-8")
    assert load_credentials(env) == ("neo4j+s://file", ("shell-user", "shell-pw"))
    assert os.environ["NEO4J_URI"] == "neo4j://shell"


def test_server_version():
    class Info:
        agent = "Neo4j/5.27-aura"

    class Records:
        records = [{"name": "Neo4j Kernel", "versions": ["5.27-aura"], "edition": "enterprise"}]

    class Driver:
        def get_server_info(self) -> Info:
            return Info()

        def execute_query(self, query: str) -> Records:
            assert "dbms.components" in query
            return Records()

    assert server_version(Driver()) == {  # type: ignore[arg-type]
        "agent": "Neo4j/5.27-aura",
        "components": [{"name": "Neo4j Kernel", "versions": ["5.27-aura"], "edition": "enterprise"}],
    }


def test_every_node_label_has_a_load_query():
    assert set(LOAD_NODES) == {"Document", "Section", "Passage", "Version"}
    assert ":DGNode:Passage" in LOAD_NODES["Passage"] and ":DGNode:Version" in LOAD_NODES["Version"]

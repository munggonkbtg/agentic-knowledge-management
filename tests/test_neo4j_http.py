"""The HTTP Query API transport (decision 76) against httpx.MockTransport: no network, no database."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import neo4j.exceptions
import pytest

from depgraph.clients import neo4j_store
from depgraph.clients.neo4j_http import HttpDriver, QueryApiError, is_http_uri, query_endpoint
from depgraph.clients.neo4j_store import delete_run, open_driver, server_version

URI = "https://abc.databases.neo4j.io"
ENDPOINT = "https://abc.databases.neo4j.io/db/neo4j/query/v2"


def ok(fields: list[str], values: list[list[Any]]) -> httpx.Response:
    return httpx.Response(202, json={"data": {"fields": fields, "values": values}, "bookmarks": ["b"]})


def error(status: int, code: str, message: str = "boom") -> httpx.Response:
    return httpx.Response(status, json={"errors": [{"code": code, "message": message}]})


def driver(handler: Any, sleeps: list[float] | None = None) -> HttpDriver:
    waits = sleeps if sleeps is not None else []
    return HttpDriver(URI, ("neo4j", "pw"), transport=httpx.MockTransport(handler), sleep=waits.append)


@pytest.mark.parametrize(
    ("uri", "endpoint"),
    [
        (URI, ENDPOINT),
        (URI + "/", ENDPOINT),
        ("HTTPS://abc.databases.neo4j.io:7473", "https://abc.databases.neo4j.io:7473/db/neo4j/query/v2"),
        (URI + "/db/graphs", "https://abc.databases.neo4j.io/db/graphs/query/v2"),
        ("http://localhost:7474", "http://localhost:7474/db/neo4j/query/v2"),
    ],
)
def test_endpoint_from_the_uri(uri: str, endpoint: str):
    assert query_endpoint(uri) == endpoint


@pytest.mark.parametrize("uri", ["neo4j+s://abc", "https://", URI + "/query/v2", URI + "/db/a/b"])
def test_bad_uris_are_refused(uri: str):
    with pytest.raises(ValueError, match="NEO4J_URI"):
        query_endpoint(uri)


def test_open_driver_picks_the_transport_by_scheme(monkeypatch: pytest.MonkeyPatch):
    assert is_http_uri("https://x") and is_http_uri("HTTP://x") and not is_http_uri("neo4j+s://x")
    with open_driver(URI, ("neo4j", "pw")) as drv:
        assert isinstance(drv, HttpDriver)
    seen: list[str] = []
    monkeypatch.setattr("neo4j.GraphDatabase.driver", lambda uri, auth: seen.append(uri) or "bolt")
    assert open_driver("neo4j+s://abc", ("neo4j", "pw")) == "bolt" and seen == ["neo4j+s://abc"]


def test_a_query_posts_statement_and_parameters_with_basic_auth():
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        return ok(["k", "n"], [["Section", 3], ["Document", 1]])

    with driver(handler) as drv, drv.session() as s:
        result = s.run("MATCH (n) RETURN n.k AS k, count(*) AS n", run_id="r1", rows=[{"a": 1.5}])
        assert list(result) == [{"k": "Section", "n": 3}, {"k": "Document", "n": 1}]
        assert result.single() == {"k": "Section", "n": 3}
    req = requests[0]
    assert str(req.url) == ENDPOINT and req.method == "POST"
    assert json.loads(req.content) == {
        "statement": "MATCH (n) RETURN n.k AS k, count(*) AS n",
        "parameters": {"run_id": "r1", "rows": [{"a": 1.5}]},
    }
    assert req.headers["authorization"] == "Basic " + base64.b64encode(b"neo4j:pw").decode()
    assert req.headers["accept"] == "application/json"


def test_no_rows_means_single_is_none():
    with driver(lambda req: ok(["n"], [])) as drv:
        assert drv.session().run("RETURN 1 AS n").single() is None


def test_store_writes_run_through_execute_write():
    """neo4j_store.delete_run (a managed-transaction function) works unchanged on the HTTP session."""
    left = [2, 0]

    def handler(req: httpx.Request) -> httpx.Response:
        assert json.loads(req.content)["statement"] == neo4j_store.DELETE_NODES
        return ok(["n"], [[left.pop(0)]])

    with driver(handler) as drv:
        assert delete_run(drv.session(), "r1") == {"nodes": 2}  # type: ignore[arg-type]


def test_server_version_over_http():
    def handler(req: httpx.Request) -> httpx.Response:
        statement = json.loads(req.content)["statement"]
        assert "dbms.components" in statement
        if "edition" in statement:
            return ok(["name", "versions", "edition"], [["Neo4j Kernel", ["5.27-aura"], "enterprise"]])
        return ok(["name", "versions"], [["Neo4j Kernel", ["5.27-aura"]]])

    with driver(handler) as drv:
        assert server_version(drv) == {
            "agent": "Neo4j/5.27-aura (HTTP Query API)",
            "components": [{"name": "Neo4j Kernel", "versions": ["5.27-aura"], "edition": "enterprise"}],
        }


@pytest.mark.parametrize(
    "response",
    [httpx.Response(401), httpx.Response(403), error(400, "Neo.ClientError.Security.Unauthorized")],
)
def test_rejected_credentials_raise_auth_error(response: httpx.Response):
    with driver(lambda req: response) as drv, pytest.raises(neo4j.exceptions.AuthError):
        drv.verify_connectivity()


def test_cypher_errors_carry_the_neo4j_code_and_are_not_retried():
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return error(400, "Neo.ClientError.Statement.SyntaxError", "Invalid input")

    with driver(handler) as drv, pytest.raises(QueryApiError) as e:
        drv.session().run("RETRUN 1")
    assert e.value.code == "Neo.ClientError.Statement.SyntaxError" and "Invalid input" in str(e.value)
    assert len(calls) == 1


def test_transient_errors_and_failed_connects_are_retried():
    answers: list[Any] = [
        httpx.ConnectError("refused"),
        error(503, "Neo.TransientError.General.DatabaseUnavailable"),
        ok(["n"], [[1]]),
    ]
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    with driver(handler, sleeps) as drv:
        assert drv.session().run("RETURN 1 AS n").single() == {"n": 1}
    assert sleeps == [1.0, 2.0]


def test_unreachable_host_raises_service_unavailable_after_the_last_try():
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    sleeps: list[float] = []
    with driver(handler, sleeps) as drv, pytest.raises(neo4j.exceptions.ServiceUnavailable, match="cannot reach"):
        drv.verify_connectivity()
    assert len(sleeps) == 2


def test_a_dropped_request_is_not_repeated():
    """A read error may come after the server ran the write: trying again could load a batch twice."""
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadError("connection reset")

    with driver(handler) as drv, pytest.raises(neo4j.exceptions.ServiceUnavailable, match="ReadError"):
        drv.session().run("CREATE (n)")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("response", "phrase"),
    [
        (httpx.Response(404, text="not found"), "HTTP 404"),
        (httpx.Response(502, text="<html>bad gateway</html>"), "answered HTTP 502 3 times"),
        (httpx.Response(500, text="oops"), "without a JSON body"),
    ],
)
def test_non_neo4j_answers_raise_service_unavailable(response: httpx.Response, phrase: str):
    with driver(lambda req: response) as drv, pytest.raises(neo4j.exceptions.ServiceUnavailable, match=phrase):
        drv.verify_connectivity()


def test_a_write_is_not_repeated_after_a_gateway_error():
    """A 504 may come after Neo4j committed the batch: sending the CREATE again would load it twice."""
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(504, text="<html>gateway timeout</html>")

    with driver(handler) as drv, pytest.raises(neo4j.exceptions.ServiceUnavailable, match="HTTP 504"):
        drv.session().execute_write(lambda tx: tx.run("CREATE (n)"))
    assert len(calls) == 1

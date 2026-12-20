"""Graph viewer (src/depgraph.viewer): queries, serialisation, repository and HTTP API, without Neo4j.

The repository is driven by a FakeReader that answers each query constant with canned rows; the API is driven
through FastAPI's TestClient with that repository injected (no driver is opened).
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from depgraph.clients.neo4j_http import HttpDriver  # noqa: E402
from depgraph.viewer import queries as q  # noqa: E402
from depgraph.viewer.app import create_app  # noqa: E402
from depgraph.viewer.db import Database, DatabaseUnavailable, QueryFailed, open_driver  # noqa: E402
from depgraph.viewer.repository import GraphRepository, NotFound  # noqa: E402
from depgraph.viewer.serialize import degree, props, to_edge, to_node  # noqa: E402
from depgraph.viewer.settings import Settings  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
RUN = "dev-pods-01"
DOC = "content/en/docs/concepts/workloads/pods/_index.md"
SEC = DOC + "#_intro"
SEC2 = DOC + "#pod-update-and-replacement"


def node(node_id: str, node_type: str = "Section", heading: list[str] | None = None) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "node_type": node_type,
        "doc_id": DOC,
        "heading_path": heading if heading is not None else ["Pods", node_id.split("#")[-1]],
        "order": 1,
        "n_tokens": 42,
        "preview": "A Pod is ...",
    }


def edge(etype: str, source: str, target: str, **attrs: Any) -> dict[str, Any]:
    return {
        "id": f"{etype}-{source}-{target}",
        "type": etype,
        "source": source,
        "target": target,
        "props": {"edge_id": "x", "edge_type": etype, "run_id": RUN, "method": "m", **attrs},
    }


class FakeReader:
    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        self.calls.append((query, params))
        a = self.answers.get(query, [])
        if isinstance(a, Exception):
            raise a
        return a(params) if callable(a) else a

    def params_of(self, query: str) -> dict[str, Any]:
        return next(p for qq, p in self.calls if qq == query)


SETTINGS = Settings(static_dir=Path("does-not-exist"))


def repo(answers: dict[str, Any]) -> tuple[GraphRepository, FakeReader]:
    r = FakeReader(answers)
    return GraphRepository(r, SETTINGS), r


# ---------------------------------------------------------------- queries


WRITE = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|LOAD\s+CSV|CALL)\b", re.IGNORECASE)


@pytest.mark.parametrize("query", q.ALL_QUERIES)
def test_queries_are_read_only_and_parameterised(query: str) -> None:
    assert not WRITE.search(query), query
    if query is not q.RUNS:
        assert "$run_id" in query  # every query except the run list is scoped to one run


def test_validate_types_and_labels() -> None:
    assert q.validate_types(None) == [
        "CONTAINS", "REFERENCES", "RELATED", "DEPENDS", "NEXT_PASSAGE", "HAS_VERSION", "SUPERSEDES"
    ]  # fmt: skip
    assert q.validate_types(["DEPENDS", "CONTAINS", "DEPENDS"]) == ["CONTAINS", "DEPENDS"]
    assert q.validate_labels(["Section"]) == ["Section"]
    with pytest.raises(q.InvalidFilter):
        q.validate_types(["CONTAINS", "FOO]->() DETACH DELETE n //"])
    with pytest.raises(q.InvalidFilter):
        q.validate_labels(["Person"])
    assert q.validate_labels(None) == ["Document", "Section", "Passage", "Version"]
    # Passages and Versions only on request (decisions 68, 77)
    assert q.overview_labels(None) == ["Document", "Section"]
    assert q.overview_labels(["Passage"]) == ["Passage"]


def test_search_leaves_passages_and_versions_out() -> None:
    assert "NOT n.node_type IN ['Passage', 'Version']" in q.SEARCH


# ---------------------------------------------------------------- serialise


def test_to_node_title_and_defaults() -> None:
    n = to_node(node(SEC, heading=["Pods", "Intro"]))
    assert (n.id, n.label, n.title, n.n_tokens) == (SEC, "Section", "Intro", 42)
    bare = to_node({"node_id": DOC})
    assert (bare.title, bare.label, bare.heading_path, bare.preview) == (DOC, "Node", [], "")


def test_to_edge_drops_run_level_props_and_unsafe_floats() -> None:
    e = to_edge(edge("RELATED", SEC, SEC2, cosine=float("nan"), rank_source=1))
    assert e.props == {"cosine": None, "method": "m", "rank_source": 1}
    assert props({"b": [1.0, float("inf")], "a": complex(1, 2)}) == {"a": "(1+2j)", "b": [1.0, None]}
    assert degree([["RELATED", 3], ["CONTAINS", 1]]) == {"CONTAINS": 1, "RELATED": 3}


# ---------------------------------------------------------------- repository


def test_overview_small_run_returns_everything() -> None:
    r, fake = repo(
        {
            q.COUNT_NODES: [{"n": 3}],
            q.NODES: [{"node": node(DOC, "Document")}, {"node": node(SEC)}, {"node": node(SEC2)}],
            q.EDGES_AMONG: [{"edge": edge("CONTAINS", DOC, SEC)}],
        }
    )
    g = r.overview(RUN, ["Document", "Section"], ["CONTAINS"], 300)
    assert [n.id for n in g.nodes] == [DOC, SEC, SEC2]
    assert [e.type for e in g.edges] == ["CONTAINS"]
    assert (g.truncated, g.total_nodes) == (False, 3)
    assert fake.params_of(q.NODES)["labels"] == ["Document", "Section"]
    assert fake.params_of(q.EDGES_AMONG)["ids"] == [DOC, SEC, SEC2]


def test_overview_large_run_falls_back_to_documents() -> None:
    r, fake = repo({q.COUNT_NODES: [{"n": 5000}], q.NODES: [{"node": node(DOC, "Document")}]})
    g = r.overview(RUN, ["Document", "Section"], ["REFERENCES"], 300)
    assert fake.params_of(q.NODES)["labels"] == ["Document"]
    assert (g.truncated, g.total_nodes, len(g.nodes)) == (True, 5000, 1)


def test_neighbours_marks_truncation_and_dedupes() -> None:
    r, fake = repo(
        {
            q.NODES_BY_ID: [{"node": node(SEC)}],
            q.NEIGHBOURS["out"]: [
                {"node": node(SEC2), "edge": edge("RELATED", SEC, SEC2)},
                {"node": node(SEC2), "edge": edge("DEPENDS", SEC, SEC2)},
                {"node": node(DOC, "Document"), "edge": edge("CONTAINS", DOC, SEC)},
            ],
            q.EDGES_AMONG: [{"edge": edge("RELATED", SEC, SEC2)}],
        }
    )
    g = r.neighbours(RUN, SEC, ["Document", "Section"], ["RELATED", "DEPENDS"], "out", limit=2)
    assert [n.id for n in g.nodes] == [SEC, SEC2]
    assert g.truncated is True
    assert fake.params_of(q.NEIGHBOURS["out"])["limit"] == 3


def test_overview_says_when_the_edges_among_its_nodes_were_cut() -> None:
    """Before, edges stopped at max_edges while the payload said nothing, so a cut graph looked complete."""
    fake = FakeReader(
        {
            q.COUNT_NODES: [{"n": 2}],
            q.NODES: [{"node": node(SEC)}, {"node": node(SEC2)}],
            q.EDGES_AMONG: [{"edge": edge("RELATED", SEC, SEC2)}, {"edge": edge("DEPENDS", SEC, SEC2)}],
        }
    )
    small = GraphRepository(fake, Settings(static_dir=Path("does-not-exist"), max_edges=1))
    g = small.overview(RUN, ["Section"], ["RELATED", "DEPENDS"], limit=10)
    assert fake.params_of(q.EDGES_AMONG)["limit"] == 2 and len(g.edges) == 1
    assert (g.truncated, g.edges_truncated) == (False, True)


def test_node_and_dependents_not_found() -> None:
    r, _ = repo({})
    with pytest.raises(NotFound):
        r.node(RUN, "nope")
    with pytest.raises(NotFound):
        r.neighbours(RUN, "nope", ["Section"], ["RELATED"], "both", 10)
    with pytest.raises(NotFound):
        r.dependents(RUN, "nope")


def test_dependents_collects_both_hops() -> None:
    r, fake = repo(
        {
            q.NODES_BY_ID: lambda p: [{"node": node(i)} for i in p["ids"]],
            q.DEPENDENTS: [{"direct": [SEC2], "two_hop": [DOC]}],
            q.EDGES_AMONG: [{"edge": edge("DEPENDS", SEC2, SEC)}],
        }
    )
    d = r.dependents(RUN, SEC)
    assert (d.direct, d.two_hop) == ([SEC2], [DOC])
    assert [n.id for n in d.graph.nodes] == [SEC, SEC2, DOC]
    assert [c for c in fake.calls if c[0] == q.EDGES_AMONG][0][1]["types"] == ["DEPENDS"]


def test_schema_unknown_run() -> None:
    r, _ = repo({q.SCHEMA_LABELS: []})
    with pytest.raises(NotFound):
        r.schema("missing")


# ---------------------------------------------------------------- HTTP API


def client(answers: dict[str, Any]) -> tuple[TestClient, FakeReader]:
    r, fake = repo(answers)
    return TestClient(create_app(SETTINGS, repository=r), base_url="http://127.0.0.1"), fake  # loopback Host


def test_api_dependents_says_whether_the_list_is_complete() -> None:
    c, _ = client({q.NODES_BY_ID: lambda p: [{"node": node(i)} for i in p["ids"]], q.DEPENDENTS: []})
    ask = lambda: c.get("/api/dependents", params={"run_id": RUN, "node_id": SEC}).json()  # noqa: E731
    assert ask()["complete"] is None and ask()["reason"]  # no upload service: nothing is known
    state = c.app.state  # type: ignore[attr-defined]
    state.depends_gap, state.upload_run_id = (lambda: "2 section(s) wait"), RUN
    assert (ask()["complete"], ask()["reason"], ask()["direct"]) == (False, "2 section(s) wait", [])
    state.depends_gap = lambda: None
    assert (ask()["complete"], ask()["reason"]) == (True, None)
    state.upload_run_id = "another-run"
    assert ask()["complete"] is None


def test_api_graph_and_headers() -> None:
    c, _ = client({q.COUNT_NODES: [{"n": 1}], q.NODES: [{"node": node(DOC, "Document")}]})
    res = c.get("/api/graph", params={"run_id": RUN})
    assert res.status_code == 200
    assert res.json()["nodes"][0]["id"] == DOC
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "script-src 'self';" in res.headers["content-security-policy"]
    assert "default-src 'self'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "path,params",
    [
        ("/api/graph", {"run_id": RUN, "types": "FOO"}),
        ("/api/graph", {"run_id": RUN, "labels": "Person"}),
        ("/api/graph", {"run_id": RUN, "limit": 999999}),
        ("/api/graph", {"run_id": RUN, "limit": 0}),
        ("/api/graph", {}),
        ("/api/search", {"run_id": RUN, "q": "x"}),
        ("/api/neighbours", {"run_id": RUN, "node_id": SEC, "direction": "sideways"}),
    ],
)
def test_api_rejects_bad_input(path: str, params: dict[str, Any]) -> None:
    c, fake = client({})
    assert c.get(path, params=params).status_code == 422
    assert fake.calls == []  # nothing reached Neo4j


def test_api_node_id_with_slash_and_hash() -> None:
    c, fake = client({q.NODE_DETAIL: [{"node": node(SEC), "props": {"text": "full"}, "degree": [["CONTAINS", 1]]}]})
    res = c.get("/api/node", params={"run_id": RUN, "node_id": SEC})
    assert res.status_code == 200
    assert res.json()["properties"] == {"text": "full"}
    assert fake.params_of(q.NODE_DETAIL)["node_id"] == SEC


def test_api_error_mapping() -> None:
    c, _ = client({q.RUNS: DatabaseUnavailable("Neo4j is not reachable"), q.SCHEMA_LABELS: QueryFailed("bad")})
    assert c.get("/api/runs").status_code == 503
    assert c.get("/api/schema", params={"run_id": RUN}).status_code == 502
    assert c.get("/api/node", params={"run_id": RUN, "node_id": "nope"}).status_code == 404


def test_api_search_lowercases() -> None:
    c, fake = client({q.SEARCH: [{"node": node(SEC), "matched": "heading"}]})
    res = c.get("/api/search", params={"run_id": RUN, "q": "  Init Container "})
    assert res.status_code == 200 and res.json()[0]["matched"] == "heading"
    assert fake.params_of(q.SEARCH)["q"] == "init container"


def test_health_without_database() -> None:
    c, _ = client({})
    assert c.get("/api/health").json() == {"status": "degraded", "neo4j": False}


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEPGRAPH_VIZ_PORT", "9001")
    monkeypatch.setenv("DEPGRAPH_VIZ_MAX_NODES", "50")
    s = Settings.from_env()
    assert (s.port, s.max_nodes, s.host) == (9001, 50, "127.0.0.1")
    monkeypatch.setenv("DEPGRAPH_VIZ_PORT", "abc")
    with pytest.raises(ValueError):
        Settings.from_env()


def test_viewer_runtime_is_in_base_dependencies() -> None:
    """The viewer app imports without the `viz` extra (decision 66), so FastAPI must be a base dependency."""
    deps = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    names = {re.split(r"[<>=!~\[ ]", d, maxsplit=1)[0] for d in deps}
    assert {"fastapi", "neo4j", "pydantic", "python-dotenv"} <= names


def test_api_graph_leaves_passages_out_unless_asked() -> None:
    c, fake = client({q.COUNT_NODES: [{"n": 1}], q.NODES: [{"node": node(DOC, "Document")}]})
    assert c.get("/api/graph", params={"run_id": RUN}).status_code == 200
    assert fake.params_of(q.NODES)["labels"] == ["Document", "Section"]
    c, fake = client({q.COUNT_NODES: [{"n": 1}], q.NODES: [{"node": node(SEC + "#psg1", "Passage")}]})
    assert c.get("/api/graph", params={"run_id": RUN, "labels": ["Section", "Passage"]}).status_code == 200
    assert fake.params_of(q.NODES)["labels"] == ["Section", "Passage"]


def test_api_neighbours_passes_labels() -> None:
    c, fake = client({q.NODES_BY_ID: [{"node": node(SEC)}], q.NEIGHBOURS["both"]: [], q.EDGES_AMONG: []})
    res = c.get("/api/neighbours", params={"run_id": RUN, "node_id": SEC, "labels": ["Document", "Section"]})
    assert res.status_code == 200
    assert fake.params_of(q.NEIGHBOURS["both"])["labels"] == ["Document", "Section"]


def test_passage_title_carries_its_order() -> None:
    n = to_node({"node_id": SEC + "#psg3", "node_type": "Passage", "heading_path": ["Pods", "Using Pods"], "order": 3})
    assert n.title == "psg3 · Using Pods" and n.label == "Passage"
    v = to_node({"node_id": DOC + "@v0002", "node_type": "Version", "heading_path": ["Pods"], "order": 2})
    assert v.title == "v2 · Pods" and v.label == "Version" and v.preview == ""


# ---------------------------------------------------------------- transport (db.py)


def test_viewer_uses_the_http_query_api_for_an_https_uri(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """An https:// NEO4J_URI goes through depgraph.clients.neo4j_http (database from the URI), not the official
    driver's preview HTTP mode, which needs aiohttp and cannot resolve the home database."""
    env = tmp_path / ".env"
    env.write_text("NEO4J_URI=https://abc.databases.neo4j.io/db/graphs\nNEO4J_USERNAME=u\nNEO4J_PASSWORD=p\n")
    drv = open_driver(env)
    assert isinstance(drv, HttpDriver) and drv.endpoint == "https://abc.databases.neo4j.io/db/graphs/query/v2"
    drv.close()

    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if "BAD" in body["statement"]:
            return httpx.Response(400, json={"errors": [{"code": "Neo.ClientError.Statement.SyntaxError"}]})
        if "DOWN" in body["statement"]:
            return httpx.Response(401, json={})
        return httpx.Response(202, json={"data": {"fields": ["run_id", "nodes"], "values": [["r1", 3]]}})

    http = HttpDriver("https://abc.databases.neo4j.io", ("u", "p"), transport=httpx.MockTransport(handler))
    db = Database(http, database="ignored")
    assert "DEPGRAPH_VIZ_DATABASE is ignored" in caplog.text
    assert db.read("MATCH (n) RETURN 1", run_id="r1") == [{"run_id": "r1", "nodes": 3}]
    assert seen[0]["parameters"] == {"run_id": "r1"}
    with pytest.raises(QueryFailed):
        db.read("BAD")
    with pytest.raises(DatabaseUnavailable):
        db.read("DOWN")
    db.close()

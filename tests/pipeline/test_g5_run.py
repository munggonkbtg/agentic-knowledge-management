"""run_g5 against an in-memory stand-in for the Neo4j driver: load, read-back checks, example query, errors.

The fake understands exactly the Cypher that G5 sends (matched against the module's own query constants), keeps
nodes and relationships in dicts and answers the check queries from them. No database is touched.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

import pytest

from depgraph.clients import neo4j_store
from depgraph.core.config import Config
from depgraph.core.errors import CheckFailed, SetupError
from depgraph.core.files import write_jsonl
from depgraph.graph.schemas import edge_id
from depgraph.pipeline import g5_neo4j
from depgraph.pipeline.g5_neo4j import (
    CHECKS,
    CONTAINS_BY_TARGET,
    CURRENT_VERSION_CHECK,
    EXAMPLE_DEPENDENTS,
    EXAMPLE_TARGET,
    run_g5,
)

EDGE_RE = re.compile(r"CREATE \(a\)-\[e:(\w+)\]->\(b\)")


class Result:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows

    def single(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def consume(self) -> None:
        pass

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self.rows)


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[tuple[str, str], dict[str, Any]] = {}  # (run_id, node_id) -> {"labels", "props"}
        self.rels: list[dict[str, Any]] = []  # {"type", "a", "b", "props"}
        self.queries: list[str] = []

    # -- writes
    def run(self, query: str, **p: Any) -> Result:
        self.queries.append(query)
        if query == neo4j_store.INDEX:
            return Result([])
        if query == neo4j_store.DELETE_NODES:
            keys = [k for k in self.nodes if k[0] == p["run_id"]][: p["limit"]]
            for k in keys:
                del self.nodes[k]
            self.rels = [r for r in self.rels if r["a"] in self.nodes and r["b"] in self.nodes]
            return Result([{"n": len(keys)}])
        for label, q in neo4j_store.LOAD_NODES.items():
            if query == q:
                for r in p["rows"]:
                    self.nodes[(r["props"]["run_id"], r["node_id"])] = {"labels": {label}, "props": r["props"]}
                return Result([])
        m = EDGE_RE.search(query)
        if m:
            n = 0
            for r in p["rows"]:
                a, b = (p["run_id"], r["source"]), (p["run_id"], r["target"])
                if a in self.nodes and b in self.nodes:
                    self.rels.append({"type": m.group(1), "a": a, "b": b, "props": r["props"]})
                    n += 1
            return Result([{"n": n}])
        return self.read(query, p)

    # -- reads (the check queries)
    def read(self, query: str, p: dict[str, Any]) -> Result:
        run = p["run_id"]
        nodes = {k: v for k, v in self.nodes.items() if k[0] == run}
        rels = [r for r in self.rels if r["props"]["run_id"] == run]
        if query == CHECKS["nodes_by_label"]:
            c = Counter(next(iter(v["labels"])) for v in nodes.values())
            return Result([{"k": k, "n": n} for k, n in c.items()])
        if query == CHECKS["edges_by_type"]:
            return Result([{"k": k, "n": n} for k, n in Counter(r["type"] for r in rels).items()])
        if query == CHECKS["contains_cycles"]:
            return Result([{"n": 0}])
        if query == CHECKS["sections_without_one_parent"]:
            parents = Counter(r["b"] for r in rels if r["type"] == "CONTAINS")
            bad = sum(1 for k, v in nodes.items() if "Section" in v["labels"] and parents[k] != 1)
            return Result([{"n": bad}])
        if query == CONTAINS_BY_TARGET:
            c = Counter(next(iter(nodes[r["b"]]["labels"])) for r in rels if r["type"] == "CONTAINS")
            return Result([{"k": k, "n": n} for k, n in c.items()])
        if query == CHECKS["passages_without_one_section_parent"]:
            bad = 0
            for k, v in nodes.items():
                if "Passage" not in v["labels"]:
                    continue
                into = [r["a"] for r in rels if r["type"] == "CONTAINS" and r["b"] == k]
                own = [a for a in into if "Section" in nodes[a]["labels"] and a[1] == v["props"]["parent_id"]]
                bad += len(into) != 1 or len(own) != 1
            return Result([{"n": bad}])
        if query == CHECKS["next_passage_across_sections"]:
            bad = 0
            for r in rels:
                if r["type"] != "NEXT_PASSAGE":
                    continue
                a, b = nodes[r["a"]], nodes[r["b"]]
                bad += (
                    "Passage" not in a["labels"]
                    or "Passage" not in b["labels"]
                    or a["props"]["parent_id"] != b["props"]["parent_id"]
                    or b["props"]["order"] != a["props"]["order"] + 1
                )
            return Result([{"n": bad}])
        if query == CHECKS["has_version_wrong_endpoints"]:
            bad = 0
            for r in rels:
                if r["type"] != "HAS_VERSION":
                    continue
                a, b = nodes[r["a"]], nodes[r["b"]]
                bad += (
                    "Document" not in a["labels"]
                    or "Version" not in b["labels"]
                    or a["props"]["doc_id"] != b["props"]["doc_id"]
                )
            return Result([{"n": bad}])
        if query == CHECKS["supersedes_not_a_chain"]:
            bad = 0
            for k, v in nodes.items():
                if "Version" not in v["labels"]:
                    continue
                outs = [nodes[r["b"]] for r in rels if r["type"] == "SUPERSEDES" and r["a"] == k]
                ok = [
                    p_ for p_ in outs
                    if "Version" in p_["labels"] and p_["props"]["doc_id"] == v["props"]["doc_id"]
                    and p_["props"]["order"] == v["props"]["order"] - 1
                ]  # fmt: skip
                bad += len(outs) != (0 if v["props"]["order"] == 1 else 1) or len(ok) != len(outs)
            return Result([{"n": bad}])
        if query == CURRENT_VERSION_CHECK:
            bad = 0
            for k, v in nodes.items():
                if "Document" not in v["labels"]:
                    continue
                current = [
                    r for r in rels
                    if r["type"] == "HAS_VERSION" and r["a"] == k and "Version" in nodes[r["b"]]["labels"]
                    and nodes[r["b"]]["props"].get("is_current")
                ]  # fmt: skip
                bad += len(current) != 1
            return Result([{"n": bad}])
        if query == CHECKS["depends_without_evidence"]:
            bad = sum(
                1
                for r in rels
                if r["type"] == "DEPENDS"
                and not all((r["props"].get(f) or "").strip() for f in ("evidence_source", "evidence_target"))
            )
            return Result([{"n": bad}])
        dep = [(r["a"][1], r["b"][1]) for r in rels if r["type"] == "DEPENDS"]
        if query == EXAMPLE_TARGET:
            c = Counter(t for _, t in dep)
            top = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
            return Result([{"id": top[0][0], "n": top[0][1]}] if top else [])
        if query == EXAMPLE_DEPENDENTS:
            s = p["node_id"]
            direct = sorted({a for a, t in dep if t == s})
            two = sorted({a for a, x in dep for x2, t in dep if x == x2 and t == s and a not in direct and a != s})
            return Result([{"direct": direct, "two_hop": two}])
        raise AssertionError(f"unexpected query: {query[:80]}")


class Tx:
    def __init__(self, g: Graph):
        self.g = g

    def run(self, query: str, **p: Any) -> Result:
        return self.g.run(query, **p)


class Session:
    def __init__(self, g: Graph):
        self.g = g

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def run(self, query: str, **p: Any) -> Result:
        return self.g.run(query, **p)

    def execute_write(self, work: Any, *args: Any, **kwargs: Any) -> Any:
        return work(Tx(self.g), *args, **kwargs)


class Driver:
    def __init__(self, g: Graph, fail: Exception | None = None):
        self.g, self.fail = g, fail

    def __enter__(self) -> Driver:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def verify_connectivity(self) -> None:
        if self.fail:
            raise self.fail

    def get_server_info(self) -> Any:
        return type("Info", (), {"agent": "Neo4j/5.27-fake"})()

    def execute_query(self, query: str) -> Any:
        rec = {"name": "Neo4j Kernel", "versions": ["5.27"], "edition": "enterprise"}
        return type("R", (), {"records": [rec]})()

    def session(self) -> Session:
        return Session(self.g)


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Graph:
    g = Graph()
    monkeypatch.setattr("neo4j.GraphDatabase.driver", lambda uri, auth: Driver(g))
    for k, v in (("NEO4J_URI", "neo4j+s://fake"), ("NEO4J_USERNAME", "neo4j"), ("NEO4J_PASSWORD", "pw")):
        monkeypatch.setenv(k, v)
    return g


def _edge(etype: str, s: str, t: str, cross: bool = False, directed: bool = True, **attrs: Any) -> dict[str, Any]:
    return {"edge_id": edge_id(etype, s, t), "edge_type": etype, "source": s, "target": t, "cross_document": cross,
            "directed": directed, "method": "test", "run_id": "test-run", "attrs": attrs}  # fmt: skip


def write_run(cfg: Config, depends_evidence: str = "quote b") -> None:
    nodes: list[dict[str, Any]] = []
    for doc in ("d1", "d2"):
        nodes.append(
            {"node_id": doc, "node_type": "Document", "doc_id": doc, "heading_path": [doc], "run_id": "test-run",
             "text": "...", "order": 0}
        )  # fmt: skip
        for i, sec in enumerate(("a", "b"), 1):
            nodes.append(
                {"node_id": f"{doc}#{sec}", "node_type": "Section", "doc_id": doc, "run_id": "test-run",
                 "heading_path": [doc, sec], "text": f"{doc} {sec}", "order": i, "parent_id": doc}
            )  # fmt: skip
    out = cfg.out_dir
    write_jsonl(out / "nodes.jsonl", nodes, None, "node_id")
    structural = [_edge("CONTAINS", d, f"{d}#{s}") for d in ("d1", "d2") for s in ("a", "b")]
    structural.append(_edge("REFERENCES", "d1#a", "d2#a", cross=True, count=1, source_unit_ids=["u"],
                            dataset_edge_ids=["x"], target_kind="section"))  # fmt: skip
    write_jsonl(out / "edges_structural.jsonl", structural, None, "edge_id")
    related = [
        _edge("RELATED", "d1#a", "d2#a", cross=True, directed=False, cosine=0.95, rank_source=1, rank_target=2),
        _edge("RELATED", "d1#b", "d2#b", cross=True, directed=False, cosine=0.91, rank_source=None, rank_target=None),
    ]
    write_jsonl(out / "edges_related.jsonl", related, None, "edge_id")
    within = [_edge("DEPENDS", "d1#b", "d1#a", evidence_source="quote a", evidence_target=depends_evidence)]
    (out / "edges_depends_within.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in within), encoding="utf-8"
    )  # raw write: a blank quote must reach G5 to exercise its check
    cross = [_edge("DEPENDS", "d2#b", "d1#b", cross=True, evidence_source="q", evidence_target="q2")]
    write_jsonl(out / "edges_depends_cross.jsonl", cross, None, "edge_id")


def test_run_g5_loads_this_run_checks_it_and_reports_dependents(cfg: Config, graph: Graph):
    write_run(cfg)
    graph.nodes[("test-run", "stale")] = {"labels": {"Section"}, "props": {"run_id": "test-run"}}
    graph.nodes[("other-run", "keep")] = {"labels": {"Section"}, "props": {"run_id": "other-run"}}
    stats = run_g5(cfg)
    assert stats["removed_before_load"] == {"nodes": 1} and ("other-run", "keep") in graph.nodes
    assert stats["checks"]["passed"] is True and stats["checks"]["counts_match_files"] is True
    edges = stats["counts"]["edges"]
    assert edges["CONTAINS"] == {"file": 4, "created": 4, "neo4j": 4}
    assert edges["RELATED"]["file"] == 1  # load_criterion top_k:5 keeps only the ranked pair
    assert edges["DEPENDS"]["neo4j"] == 2 and edges["REFERENCES"]["neo4j"] == 1
    assert stats["counts"]["nodes"] == {
        "Document": {"file": 2, "neo4j": 2},
        "Section": {"file": 4, "neo4j": 4},
        "Passage": {"file": 0, "neo4j": 0},  # a run without passages.jsonl loads as before
        "Version": {"file": 0, "neo4j": 0},  # likewise without versions.jsonl
    }
    assert "documents_without_one_current_version" not in stats["checks"]
    assert stats["counts"]["contains_by_target"] == {"Section": {"file": 4, "neo4j": 4}}
    assert stats["example_dependents_query"] == {
        "section": "d1#a",
        "direct_dependents": ["d1#b"],
        "two_hop_dependents": ["d2#b"],
    }
    assert stats["neo4j"]["agent"] == "Neo4j/5.27-fake" and stats["related_load_criterion"] == "top_k:5"
    assert (cfg.out_dir / "stats" / "g5_neo4j.json").exists() and (cfg.run_dir / "stats_g5.json").exists()


def test_run_g5_over_the_http_query_api(cfg: Config, graph: Graph, monkeypatch: pytest.MonkeyPatch):
    """NEO4J_URI=https://... sends the same Cypher as HTTP requests; the JSON round trip keeps the
    numbers the fake compares (limit, order) as ints."""
    import functools

    import httpx

    from depgraph.clients.neo4j_http import HttpDriver

    statements: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        statements.append(body["statement"])
        if body["statement"] == "RETURN 1 AS n":
            fields, rows = ["n"], [{"n": 1}]
        elif "dbms.components" in body["statement"]:
            fields = ["name", "versions", "edition"]
            rows = [{"name": "Neo4j Kernel", "versions": ["5.27-aura"], "edition": "enterprise"}]
        else:
            rows = graph.run(body["statement"], **body["parameters"]).rows
            fields = list(rows[0]) if rows else []
        values = [[r[f] for f in fields] for r in rows]
        return httpx.Response(202, json={"data": {"fields": fields, "values": values}})

    monkeypatch.setenv("NEO4J_URI", "https://fake.databases.neo4j.io")
    monkeypatch.setattr(
        neo4j_store, "HttpDriver", functools.partial(HttpDriver, transport=httpx.MockTransport(handler))
    )
    monkeypatch.setattr("neo4j.GraphDatabase.driver", lambda uri, auth: pytest.fail("Bolt driver used"))
    write_run(cfg)
    write_passages(cfg)
    stats = run_g5(cfg)
    assert stats["checks"]["passed"] is True
    assert stats["counts"]["nodes"]["Passage"] == {"file": 3, "neo4j": 3}
    assert stats["counts"]["edges"]["DEPENDS"] == {"file": 2, "created": 2, "neo4j": 2}
    assert stats["neo4j"]["agent"] == "Neo4j/5.27-aura (HTTP Query API)"
    assert statements[0] == "RETURN 1 AS n" and neo4j_store.INDEX in statements


@pytest.mark.parametrize(("exc", "phrase"), [("AuthError", "Unauthorized"), ("ServiceUnavailable", "cannot reach")])
def test_run_g5_connection_problems_are_setup_errors(cfg: Config, graph: Graph, monkeypatch, exc: str, phrase: str):
    import neo4j.exceptions

    write_run(cfg)
    monkeypatch.setattr("neo4j.GraphDatabase.driver", lambda uri, auth: Driver(graph, getattr(neo4j.exceptions, exc)()))
    with pytest.raises(SetupError) as e:
        run_g5(cfg)
    assert e.value.exit_code == 2 and phrase in str(e.value)


def test_run_g5_batch_size_outside_range_stops(make_config, graph: Graph):
    cfg = make_config(neo4j={"batch_size": 50})
    write_run(cfg)
    with pytest.raises(SetupError, match="batch_size 50 outside 500-1000"):
        run_g5(cfg)


def test_a_query_without_a_row_is_a_setup_error():
    class NoRow:
        def run(self, query: str, **params: Any) -> Result:
            return Result([])

    with pytest.raises(SetupError, match="Neo4j returned no row") as e:
        g5_neo4j._single(NoRow(), "MATCH (n) RETURN count(n) AS n")
    assert e.value.exit_code == 2


def write_passages(cfg: Config, next_edges: list[tuple[str, str]] | None = None) -> None:
    """Two passages under d1#a and one under d1#b, with their CONTAINS and NEXT_PASSAGE edges."""
    ps = [("d1#a", 1), ("d1#a", 2), ("d1#b", 1)]
    rows = [
        {"node_id": f"{sec}#psg{k}", "node_type": "Passage", "doc_id": "d1", "parent_id": sec, "order": k,
         "heading_path": ["d1"], "text": f"{sec} part {k}", "unit_ids": [f"{sec}#p{k}"], "run_id": "test-run"}
        for sec, k in ps
    ]  # fmt: skip
    write_jsonl(cfg.out_dir / "passages.jsonl", rows, None, "node_id")
    edges = [_edge("CONTAINS", sec, f"{sec}#psg{k}") for sec, k in ps]
    pairs = [("d1#a#psg1", "d1#a#psg2")] if next_edges is None else next_edges
    edges += [_edge("NEXT_PASSAGE", a, b) for a, b in pairs]
    write_jsonl(cfg.out_dir / "edges_passage.jsonl", edges, None, "edge_id")


def test_run_g5_loads_passages_and_counts_contains_by_target(cfg: Config, graph: Graph):
    write_run(cfg)
    write_passages(cfg)
    stats = run_g5(cfg)
    assert stats["checks"]["passed"] is True
    assert stats["checks"]["passages_without_one_section_parent"] == 0
    assert stats["checks"]["next_passage_across_sections"] == 0
    assert stats["counts"]["nodes"]["Passage"] == {"file": 3, "neo4j": 3}
    assert stats["counts"]["edges"]["CONTAINS"] == {"file": 7, "created": 7, "neo4j": 7}
    assert stats["counts"]["edges"]["NEXT_PASSAGE"] == {"file": 1, "created": 1, "neo4j": 1}
    assert stats["counts"]["contains_by_target"] == {
        "Passage": {"file": 3, "neo4j": 3},
        "Section": {"file": 4, "neo4j": 4},
    }
    assert stats["checks"]["sections_without_one_parent"] == 0  # passages do not count as section parents


def write_versions(cfg: Config, current: tuple[bool, bool] = (False, True), chain: bool = True) -> None:
    """Two versions of d1 and one of d2, with HAS_VERSION and (when `chain`) SUPERSEDES d1@v0002 -> d1@v0001."""
    vs = [("d1", 1, current[0]), ("d1", 2, current[1]), ("d2", 1, True)]
    rows = [
        {"node_id": f"{d}@v{k:04d}", "node_type": "Version", "doc_id": d, "heading_path": [d], "order": k,
         "content_hash": "h", "is_current": cur, "run_id": "test-run"}
        for d, k, cur in vs
    ]  # fmt: skip
    write_jsonl(cfg.out_dir / "versions.jsonl", rows, None, "node_id")
    edges = [_edge("HAS_VERSION", d, f"{d}@v{k:04d}") for d, k, _ in vs]
    if chain:
        edges.append(_edge("SUPERSEDES", "d1@v0002", "d1@v0001"))
    write_jsonl(cfg.out_dir / "edges_version.jsonl", edges, None, "edge_id")


def test_run_g5_loads_versions_and_checks_them(cfg: Config, graph: Graph):
    write_run(cfg)
    write_versions(cfg)
    stats = run_g5(cfg)
    assert stats["checks"]["passed"] is True
    assert stats["checks"]["documents_without_one_current_version"] == 0
    assert stats["checks"]["supersedes_not_a_chain"] == 0 and stats["checks"]["has_version_wrong_endpoints"] == 0
    assert stats["counts"]["nodes"]["Version"] == {"file": 3, "neo4j": 3}
    assert stats["counts"]["edges"]["HAS_VERSION"] == {"file": 3, "created": 3, "neo4j": 3}
    assert stats["counts"]["edges"]["SUPERSEDES"] == {"file": 1, "created": 1, "neo4j": 1}
    assert stats["counts"]["contains_by_target"] == {"Section": {"file": 4, "neo4j": 4}}  # HAS_VERSION is apart


def _blank_evidence(cfg: Config) -> None:
    write_run(cfg, depends_evidence=" ")


def _next_passage_across_sections(cfg: Config) -> None:
    write_run(cfg)
    write_passages(cfg, next_edges=[("d1#a#psg2", "d1#b#psg1")])


def _two_current_versions(cfg: Config) -> None:
    write_run(cfg)
    write_versions(cfg, current=(True, True))


def _no_supersedes_chain(cfg: Config) -> None:
    write_run(cfg)
    write_versions(cfg, chain=False)


@pytest.mark.parametrize(
    ("writer", "check"),
    [
        (_blank_evidence, "depends_without_evidence"),
        (_next_passage_across_sections, "next_passage_across_sections"),
        (_two_current_versions, "documents_without_one_current_version"),
        (_no_supersedes_chain, "supersedes_not_a_chain"),
    ],
)
def test_run_g5_failing_check_stops_with_code_3(
    cfg: Config, graph: Graph, writer: Callable[[Config], None], check: str
):
    writer(cfg)
    with pytest.raises(CheckFailed) as e:
        run_g5(cfg)
    assert e.value.exit_code == 3
    assert str(e.value) == f"STOP: Neo4j checks failed; see {cfg.out_dir / 'stats' / 'g5_neo4j.json'}"
    written = json.loads((cfg.out_dir / "stats" / "g5_neo4j.json").read_text(encoding="utf-8"))
    assert written["checks"][check] == 1 and written["checks"]["passed"] is False


def _stats_on_old_nodes(cfg: Config, name: str) -> None:
    """A stage's stats that record a nodes.jsonl other than the current one (the texts changed after it ran)."""
    lay = cfg.layout
    lay.stats(name).parent.mkdir(parents=True, exist_ok=True)
    lay.stats(name).write_text(json.dumps({"inputs_sha256": {lay.rel(lay.nodes): "0" * 64}}), encoding="utf-8")


def test_run_g5_refuses_edges_built_from_older_section_texts(cfg: Config, graph: Graph):
    write_run(cfg)
    _stats_on_old_nodes(cfg, "g3_depends_within")
    graph.nodes[("test-run", "loaded")] = {"labels": {"Section"}, "props": {"run_id": "test-run"}}
    with pytest.raises(CheckFailed, match="g3 ran on another nodes.jsonl") as e:
        run_g5(cfg)
    assert e.value.exit_code == 3
    assert ("test-run", "loaded") in graph.nodes  # refused before the delete: the loaded graph stays


def test_run_g5_in_an_upload_job_leaves_the_text_check_to_the_job(
    cfg: Config, graph: Graph, monkeypatch: pytest.MonkeyPatch
):
    from depgraph.core.config import UPLOAD_JOB_ENV

    write_run(cfg)
    _stats_on_old_nodes(cfg, "g4_depends_cross")
    monkeypatch.setenv(UPLOAD_JOB_ENV, "job-1")  # the job pruned the DEPENDS of changed sections after g2
    assert run_g5(cfg)["checks"]["passed"] is True

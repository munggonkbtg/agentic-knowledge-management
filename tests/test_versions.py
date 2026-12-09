"""Version nodes (decision 77): records -> nodes and edges, the checks, and G1 with and without a versions file."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from depgraph.cli import main
from depgraph.core.errors import SetupError
from depgraph.shared.files import read_jsonl, sha256_file
from depgraph.shared.schemas import Edge, Node, Version, VersionRecord
from depgraph.shared.versions import (
    VERSION_SCHEMA,
    build_versions,
    load_version_records,
    validate_versions,
    version_edges,
)

FIXTURES = Path(__file__).parent / "fixtures" / "datasets"
PREFIX = "content/en/docs/"
W, G = PREFIX + "concepts/widgets.md", PREFIX + "concepts/gears.md"


def doc(doc_id: str, title: str = "Title") -> Node:
    return Node(
        node_id=doc_id, node_type="Document", doc_id=doc_id, heading_path=[title], order=0, text=None,
        content_hash="x", n_tokens=1, truncated_for_embedding=False, run_id="r",
    )  # fmt: skip


def record(doc_id: str, order: int, current: bool, content_hash: str = "h", **kw: Any) -> dict[str, Any]:
    return {
        "doc_id": doc_id, "heading_path": [], "order": order, "content_hash": content_hash,
        "created_at": "2026-12-09T00:00:00Z", "job_id": None if order == 1 else f"job-{order}",
        "upload_as": "initial" if order == 1 else "existing_knowledge_update",
        "detected_as": "initial" if order == 1 else "existing_knowledge_update", "is_current": current,
        "history_path": None if current else f"history/{doc_id}/v{order:04d}.md", "version_schema": VERSION_SCHEMA,
        **kw,
    }  # fmt: skip


def layer(records: list[dict[str, Any]], docs: dict[str, Node]) -> tuple[list[Version], list[Edge]]:
    versions = build_versions([VersionRecord.model_validate(r) for r in records], docs, "r")
    return versions, version_edges(versions, "r")


# ---------------------------------------------------------------- schema and records


def test_current_version_has_no_history_and_older_ones_do():
    with pytest.raises(ValueError, match="history_path"):
        VersionRecord.model_validate({**record("d", 1, True), "history_path": "x.md"})
    with pytest.raises(ValueError, match="history_path"):
        VersionRecord.model_validate({**record("d", 1, False), "history_path": None})
    with pytest.raises(ValueError, match="node_id"):
        Version(**record("d", 2, True), node_id="d@v2", run_id="r")


def test_load_records_missing_file_is_no_versions(tmp_path: Path):
    assert load_version_records(None) == [] and load_version_records(tmp_path / "none.jsonl") == []


def test_load_records_names_the_bad_line(tmp_path: Path):
    path = tmp_path / "versions.jsonl"
    path.write_text(json.dumps(record("d", 1, True)) + "\n\n" + '{"doc_id": "d"}\n', encoding="utf-8")
    with pytest.raises(SetupError, match="line 3") as e:
        load_version_records(path)
    assert e.value.exit_code == 2
    path.write_text("".join(json.dumps(record("d", 1, c)) + "\n" for c in (True, False)), encoding="utf-8")
    with pytest.raises(SetupError, match="repeats version 1"):
        load_version_records(path)


# ---------------------------------------------------------------- nodes, edges, checks


def test_two_versions_make_a_chain_and_pass_the_checks():
    docs = {"d": doc("d", "Pods"), "e": doc("e")}
    versions, edges = layer(
        [record("d", 1, False), record("d", 2, True, "h2"), record("e", 1, True), record("out-of-scope", 1, True)],
        docs,
    )
    assert [v.node_id for v in versions] == ["d@v0001", "d@v0002", "e@v0001"]
    assert versions[0].heading_path == ["Pods"]  # a record without a title takes the Document's
    pairs = sorted((e.edge_type, e.source, e.target) for e in edges)
    assert pairs == [
        ("HAS_VERSION", "d", "d@v0001"),
        ("HAS_VERSION", "d", "d@v0002"),
        ("HAS_VERSION", "e", "e@v0001"),
        ("SUPERSEDES", "d@v0002", "d@v0001"),
    ]
    assert all(e.method == VERSION_SCHEMA and not e.attrs and not e.cross_document for e in edges)
    checks = validate_versions(versions, edges, docs, {"d": "h2", "e": "h"}, "")
    assert not any(checks.values()), checks


@pytest.mark.parametrize(
    ("records", "inputs", "check"),
    [
        ([record("d", 1, True)], {"d": "other"}, "current_version_hash_not_in_manifest"),
        ([record("d", 1, True), record("d", 3, False)], {"d": "h"}, "version_orders_not_contiguous"),
        ([record("d", 1, True), record("d", 2, False)], {"d": "h"}, "current_version_not_latest"),
        ([record("d", 1, False)], {"d": "h"}, "documents_without_one_current_version"),
        ([], {}, "documents_without_one_current_version"),  # a document with no version at all
    ],
)
def test_checks_catch_a_broken_layer(records: list[dict[str, Any]], inputs: dict[str, str], check: str):
    docs = {"d": doc("d")}
    versions, edges = layer(records, docs)
    found = validate_versions(versions, edges, docs, inputs, "")[check]
    assert found and all(x.startswith("d") for x in found)


def test_checks_catch_missing_or_extra_edges():
    docs = {"d": doc("d")}
    versions, edges = layer([record("d", 1, False), record("d", 2, True)], docs)
    no_chain = [e for e in edges if e.edge_type != "SUPERSEDES"]
    assert validate_versions(versions, no_chain, docs, {"d": "h"}, "")["supersedes_not_a_chain"] == ["d"]
    no_owner = [e for e in edges if e.target != "d@v0001" or e.edge_type != "HAS_VERSION"]
    assert validate_versions(versions, no_owner, docs, {"d": "h"}, "")["versions_without_one_document"] == ["d@v0001"]


# ---------------------------------------------------------------- G1 on a real corpus


def words(text: str) -> int:
    return len(text.split())


@pytest.fixture(autouse=True)
def no_tokenizers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("depgraph.shared.ingest.token_counter", lambda encoding: words)
    monkeypatch.setattr("depgraph.shared.embedding.embedding_token_count", lambda emb, text: words(text))


G1_FILES = ("nodes.jsonl", "edges_structural.jsonl", "passages.jsonl", "edges_passage.jsonl")


def test_g1_without_versions_is_unchanged_and_with_two_versions_passes(make_config, tmp_path: Path):
    dataset = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-hugo", dataset)
    versions_file = tmp_path / "kb" / "versions.jsonl"
    cfg = make_config(dataset={"root": str(dataset), "versions": str(versions_file)})
    args = ["--config", str(tmp_path / "config" / "test.yaml")]
    assert main([*args, "g0", "--no-env"]) == 0
    assert main([*args, "g1"]) == 0
    before = {f: (cfg.out_dir / f).read_bytes() for f in G1_FILES}
    assert not cfg.layout.versions.exists() and not cfg.layout.edges_version.exists()
    stats = json.loads(cfg.layout.stats("g1_structural").read_text(encoding="utf-8"))
    assert stats["version"] == {"enabled": False}

    docs = [n for n in read_jsonl(cfg.layout.nodes) if n["node_type"] == "Document"]
    rows = [record(d["doc_id"], 1, d["doc_id"] != W, sha256_file(dataset / "docs" / d["doc_id"].removeprefix(PREFIX)))
            for d in docs]  # fmt: skip
    rows.append(record(W, 2, True, sha256_file(dataset / "docs" / "concepts" / "widgets.md")))
    versions_file.parent.mkdir(parents=True)
    versions_file.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    assert main([*args, "g1"]) == 0  # the versions file is part of G1's fingerprint, so G1 runs again
    assert {f: (cfg.out_dir / f).read_bytes() for f in G1_FILES} == before  # nodes and edges untouched
    versions = read_jsonl(cfg.layout.versions)
    assert len(versions) == len(docs) + 1
    assert {v["node_id"]: v["is_current"] for v in versions if v["doc_id"] == W} == {
        W + "@v0001": False,
        W + "@v0002": True,
    }
    edges = read_jsonl(cfg.layout.edges_version)
    assert [(e["source"], e["target"]) for e in edges if e["edge_type"] == "SUPERSEDES"] == [
        (W + "@v0002", W + "@v0001")
    ]
    stats = json.loads(cfg.layout.stats("g1_structural").read_text(encoding="utf-8"))
    assert stats["version"]["versions"] == len(docs) + 1 and stats["version"]["edges"]["SUPERSEDES"] == 1
    assert all(n == 0 for n in stats["checks"].values())

    versions_file.unlink()  # back to no versions: G1 removes the files it wrote, so G5 does not load them
    assert main([*args, "g1"]) == 0
    assert not cfg.layout.versions.exists() and not cfg.layout.edges_version.exists()


def test_g1_stops_when_the_current_version_is_not_the_file_in_docs(make_config, tmp_path: Path, capsys):
    dataset = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-hugo", dataset)
    versions_file = tmp_path / "versions.jsonl"
    cfg = make_config(dataset={"root": str(dataset), "versions": str(versions_file)})
    args = ["--config", str(tmp_path / "config" / "test.yaml")]
    assert main([*args, "g0", "--no-env"]) == 0
    assert main([*args, "g1"]) == 0
    docs = [n["doc_id"] for n in read_jsonl(cfg.layout.nodes) if n["node_type"] == "Document"]
    versions_file.write_text("".join(json.dumps(record(d, 1, True, "stale")) + "\n" for d in docs), encoding="utf-8")
    assert main([*args, "g1"]) == 3
    assert "current_version_hash_not_in_manifest" in capsys.readouterr().err

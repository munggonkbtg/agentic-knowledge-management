"""Ingest end to end on small dataset folders: outputs, scope, read-only source, spec errors."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from depgraph.cli import main
from depgraph.shared.files import read_jsonl
from depgraph.shared.ingest import build_corpus, run_ingest
from depgraph.shared.ingest.dataset import open_source

FIXTURES = Path(__file__).parent / "fixtures" / "datasets"


def words(text: str) -> int:
    return len(text.split())


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def no_tiktoken(monkeypatch):
    monkeypatch.setattr("depgraph.shared.ingest.token_counter", lambda encoding: words)


def refs(edges):
    return {(e["source"], e["target"]) for e in edges if e["edge_type"] == "REFERENCES"}


def test_hugo_fixture(tmp_path, no_tiktoken):
    src = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-hugo", src)
    before = tree_hash(src)
    stats = run_ingest(src, tmp_path / "out")
    assert tree_hash(src) == before  # the dataset is never written to
    docs = read_jsonl(tmp_path / "out" / "documents.jsonl")
    w, g = "content/en/docs/concepts/widgets.md", "content/en/docs/concepts/gears.md"
    assert [d["doc_id"] for d in docs] == [g, w]
    assert docs[0]["snapshot_sha"] == "abc123"
    excluded = {r["doc_id"]: r["reason"] for r in read_jsonl(tmp_path / "out" / "excluded.jsonl")}
    assert excluded == {
        "content/en/docs/README.md": "readme",
        "content/en/docs/concepts/hidden.md": "front_matter:headless",
        "content/en/docs/glossary/widget.md": "excluded:glossary/**",
    }
    edges = read_jsonl(tmp_path / "out" / "edges.jsonl")
    assert refs(edges) == {
        (g + "#_intro#p1", w),  # via the front-matter alias /docs/old-widgets/
        (w + "#using-widgets#p1", g + "#sizes"),  # anchor resolved
        (w + "#whats-next#l1", g),  # {{< ref >}} and the absolute site URL, merged
    }
    units = {u["unit_id"]: u for u in read_jsonl(tmp_path / "out" / "units.jsonl")}
    assert units[w + "#whats-next"]["heading_path"] == ["Widgets", "What's next"]  # i18n from _site/
    assert units[w + "#_intro#p1"]["text"] == "A widget is a part."
    assert stats["dialect"] == "hugo" and stats["links"]["target_out_of_scope"] == 1  # glossary page excluded
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["site_files"]) == ["i18n/en.toml"] and len(manifest["inputs"]) == 5


def test_commonmark_fixture_needs_no_spec():
    src = open_source(FIXTURES / "mini-commonmark")
    assert src.spec.name == "mini-commonmark" and src.spec_sha256 is None
    docs, units, edges, det = build_corpus(src, words)
    assert [d["doc_id"] for d in docs] == ["README.md", "guide/deploy.md", "guide/setup.md"]
    assert refs(edges) == {
        ("README.md#handbook#p1", "guide/setup.md"),
        ("README.md#handbook#p1", "guide/deploy.md#deploy/rollback"),
        ("guide/deploy.md#deploy#p1", "guide/setup.md#configure"),
        ("guide/setup.md#install#p1", "README.md"),
        ("guide/setup.md#configure#p1", "guide/setup.md#install"),
    }
    assert [u["href"] for u in det["unresolved"]] == ["old.md"]


def test_crlf_gives_the_same_corpus(tmp_path):
    for name, nl in (("lf", b"\n"), ("crlf", b"\r\n")):
        (tmp_path / name / "docs").mkdir(parents=True)
        (tmp_path / name / "docs" / "a.md").write_bytes(nl.join([b"# A", b"", b"text", b"", b"## B", b"", b"x", b""]))
    assert (
        build_corpus(open_source(tmp_path / "lf"), words)[:3] == build_corpus(open_source(tmp_path / "crlf"), words)[:3]
    )


def test_spec_errors(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "dataset.yaml").write_text("name: x\ndialetc: hugo\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        open_source(tmp_path)
    with pytest.raises(FileNotFoundError):
        open_source(tmp_path / "nothing")


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda root: None, "no docs/ folder"),
        (lambda root: (root / "docs").mkdir(), "no .md files under"),
        (
            lambda root: ((root / "docs").mkdir(), (root / "docs" / "a.png").write_bytes(b"x")),
            "(1 other files)",
        ),
        (
            lambda root: (
                (root / "docs").mkdir(),
                (root / "docs" / "a.md").write_text("# A\n"),
                (root / "dataset.yaml").write_text("scope:\n  include: ['x/**']\n"),
            ),
            "no documents in scope (1 files",
        ),
        (
            lambda root: ((root / "docs").mkdir(), (root / "dataset.yaml").write_text("dialetc: hugo\n")),
            "dataset.yaml is invalid (dialetc: Extra inputs are not permitted)",
        ),
        (
            lambda root: ((root / "docs").mkdir(), (root / "dataset.yaml").write_text("- a\n- b\n")),
            "dataset.yaml cannot be read",
        ),
        (
            lambda root: ((root / "docs").mkdir(), (root / "dataset.yaml").write_text("name: [unclosed\n")),
            "dataset.yaml cannot be read",
        ),
    ],
)
def test_cli_setup_problems_stop_with_exit_2(tmp_path, no_tiktoken, capsys, setup, message):
    root = tmp_path / "ds"
    root.mkdir()
    setup(root)
    assert main(["ingest", "--dataset", str(root), "--out", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("STOP: dataset ") and message in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()  # nothing written


def test_bom_does_not_hide_front_matter(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_bytes(
        b"\xef\xbb\xbf---\r\ntitle: BOM Page\r\n---\r\n\r\n# Heading\r\n\r\ntext\r\n"
    )
    docs, units, _, _ = build_corpus(open_source(tmp_path), words)
    assert docs[0]["title"] == "BOM Page" and docs[0]["front_matter"] == {"title": "BOM Page"}
    assert [u["unit_id"] for u in units if u["unit_type"] == "section"] == ["a.md#heading"]


def test_ingest_cli_writes_the_same_corpus(tmp_path, no_tiktoken):
    run_ingest(FIXTURES / "mini-hugo", tmp_path / "a")
    assert main(["ingest", "--dataset", str(FIXTURES / "mini-hugo"), "--out", str(tmp_path / "b")]) == 0
    for name in ("documents.jsonl", "units.jsonl", "edges.jsonl"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_missing_dataset_folder_is_named(tmp_path, capsys):
    assert main(["ingest", "--dataset", str(tmp_path / "data"), "--out", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("STOP: dataset ") and "data" in err and "does not exist" in err


def test_unreadable_file_stops_without_traceback(tmp_path, no_tiktoken, capsys, monkeypatch):
    root = tmp_path / "ds"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("# A\n", encoding="utf-8")
    (root / "docs" / "locked.md").write_text("# B\n", encoding="utf-8")
    real = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self.name == "locked.md":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert main(["ingest", "--dataset", str(root), "--out", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err
    assert "cannot read" in err and "locked.md" in err and "Permission denied" in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_g0_g1_build_from_a_data_folder(make_config, tmp_path, no_tiktoken, capsys):
    """The documented path: markdown dropped into <repo>/data/docs/, then g0 and g1 with dataset.root: data."""
    docs = tmp_path / "data" / "docs"
    (docs / "guide").mkdir(parents=True)
    (docs / "intro.md").write_text("# Intro\n\n## Start\n\nRead [setup](guide/setup.md#install).\n", encoding="utf-8")
    (docs / "guide" / "setup.md").write_text("# Setup\n\n## Install\n\nRun it.\n", encoding="utf-8")
    cfg = make_config(dataset={"root": "data"}, scope={"include": ["**"]})
    assert cfg.dataset.root == (tmp_path / "data").resolve()

    for stage in (["g0", "--no-env"], ["g1"]):
        assert main(["--config", str(cfg.config_file), *stage]) == 0, capsys.readouterr().err
    nodes = read_jsonl(cfg.layout.nodes)
    assert {n["doc_id"] for n in nodes if n["node_type"] == "Document"} == {"intro.md", "guide/setup.md"}
    edges = read_jsonl(cfg.layout.edges_structural)
    assert ("intro.md#intro/start", "guide/setup.md#setup/install") in {
        (e["source"], e["target"]) for e in edges if e["edge_type"] == "REFERENCES"
    }


def test_a_crash_while_writing_leaves_no_manifest(tmp_path, no_tiktoken, monkeypatch):
    import depgraph.shared.ingest as ingest

    (tmp_path / "d" / "docs").mkdir(parents=True)
    (tmp_path / "d" / "docs" / "a.md").write_text("# A\n\ntext\n", encoding="utf-8")
    out = tmp_path / "corpus"
    run_ingest(tmp_path / "d", out)
    assert (out / "manifest.json").exists()
    real = ingest.write_jsonl_ordered

    def crash_on_edges(path, rows):
        if path.name == "edges.jsonl":
            raise KeyboardInterrupt
        return real(path, rows)

    monkeypatch.setattr(ingest, "write_jsonl_ordered", crash_on_edges)
    with pytest.raises(KeyboardInterrupt):
        run_ingest(tmp_path / "d", out)
    assert not (out / "manifest.json").exists()  # units.jsonl is new, edges.jsonl old: no stage may read them

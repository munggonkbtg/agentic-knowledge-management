"""Ingest end to end on small dataset folders: outputs, scope, read-only source, spec errors, parity check."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from depgraph.cli import main
from depgraph.infra.jsonl import read_jsonl
from depgraph.infra.source import open_source
from depgraph.pipeline.ingest import build_corpus, run_ingest
from depgraph.pipeline.parity import parity_check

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
    monkeypatch.setattr("depgraph.pipeline.ingest.token_counter", lambda encoding: words)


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
        (lambda root: (root / "docs").mkdir(), "no documents in scope (0 files"),
        (
            lambda root: ((root / "docs").mkdir(), (root / "docs" / "a.png").write_bytes(b"x")),
            "excluded: {'not_markdown': 1}",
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


def test_parity_check_and_cli(tmp_path, no_tiktoken, capsys):
    run_ingest(FIXTURES / "mini-hugo", tmp_path / "a")
    assert main(["ingest", "--dataset", str(FIXTURES / "mini-hugo"), "--out", str(tmp_path / "b")]) == 0
    assert parity_check(tmp_path / "a", tmp_path / "b")["identical"]
    lines = (tmp_path / "b" / "units.jsonl").read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[1])
    rec["text"] = "changed"
    lines[1] = json.dumps(rec, ensure_ascii=False)
    (tmp_path / "b" / "units.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    res = parity_check(tmp_path / "a", tmp_path / "b")
    assert not res["identical"] and res["files"]["units.jsonl"]["different_fields"] == {"text": 1}
    capsys.readouterr()
    assert main(["parity-check", "--corpus", str(tmp_path / "a"), "--against", str(tmp_path / "b")]) == 3

"""G0 ingests dataset.root into the run's corpus; G1 reads that corpus (+ holdout). Stale or missing corpus stops."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from depgraph.cli import main
from depgraph.shared.files import read_jsonl
from depgraph.shared.ingest.corpus import CorpusMissing, corpus_inputs, load_corpus

FIXTURES = Path(__file__).parent / "fixtures" / "datasets"
W, G = "content/en/docs/concepts/widgets.md", "content/en/docs/concepts/gears.md"


def words(text: str) -> int:
    return len(text.split())


@pytest.fixture(autouse=True)
def no_tokenizers(monkeypatch):
    monkeypatch.setattr("depgraph.shared.ingest.token_counter", lambda encoding: words)
    monkeypatch.setattr("depgraph.shared.embedding.embedding_token_count", lambda emb, text: words(text))


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-hugo", root)
    return root


def config_path(tmp_path) -> str:
    return str(tmp_path / "config" / "test.yaml")


def test_missing_corpus_stops(make_config, dataset):
    cfg = make_config(dataset={"root": str(dataset)})
    with pytest.raises(CorpusMissing, match="run g0 first"):
        load_corpus(cfg)


def test_g0_then_g1_from_raw_markdown(make_config, dataset, tmp_path, capsys):
    cfg = make_config(dataset={"root": str(dataset)}, scope={"include": ["concepts/**"]})
    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 0
    edge = next(
        e
        for e in read_jsonl(cfg.corpus_dir / "edges.jsonl")
        if e["target"] == G + "#sizes" and e["edge_type"] == "REFERENCES"
    )
    mask = {
        "edge_id": edge["edge_id"],
        "source_unit_id": edge["source"],
        "ancestor_unit_ids": [W + "#using-widgets", W],
        "raw_link": edge["evidence"]["raw_link"],
    }
    holdout = tmp_path / "masks.jsonl"
    holdout.write_text(json.dumps(mask) + "\n", encoding="utf-8")
    cfg = make_config(dataset={"root": str(dataset), "holdout": str(holdout)}, scope={"include": ["concepts/**"]})

    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 0
    g0 = json.loads((cfg.out_dir / "stats" / "g0_corpus.json").read_text(encoding="utf-8"))
    assert g0["scope"]["doc_ids"] == [G, W] and g0["holdout"]["links"] == 1 and g0["ingest"]["dialect"] == "hugo"

    assert main(["--config", config_path(tmp_path), "g1"]) == 0
    g1 = json.loads((cfg.out_dir / "stats" / "g1_structural.json").read_text(encoding="utf-8"))
    assert g1["counts"]["masks_applied"] == 1 and not any(g1["checks"].values())
    nodes = {n["node_id"]: n for n in read_jsonl(cfg.out_dir / "nodes.jsonl")}
    assert {G, W} <= set(nodes) and not any(n.startswith("content/en/docs/glossary") for n in nodes)
    refs = {(e["source"], e["target"]) for e in read_jsonl(cfg.out_dir / "edges_structural.jsonl")}
    assert (W + "#using-widgets", G + "#sizes") not in refs  # masked by the holdout
    assert (W + "#whats-next", G + "#_intro") in refs or any(s == W + "#whats-next" for s, _ in refs)

    # unchanged inputs: g1 skips; a new holdout changes the fingerprint
    before = corpus_inputs(cfg)
    capsys.readouterr()
    assert main(["--config", config_path(tmp_path), "g1"]) == 0
    assert "skipped" in json.loads(capsys.readouterr().out)
    holdout.write_text("", encoding="utf-8")
    assert corpus_inputs(cfg)["holdout"] != before["holdout"]


def test_scope_include_and_limit(make_config, dataset, tmp_path):
    cfg = make_config(dataset={"root": str(dataset)}, scope={"include": ["concepts/w*"], "limit_docs": None})
    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 0
    assert load_corpus(cfg).scope_docs == [W]
    cfg = make_config(dataset={"root": str(dataset)}, scope={"include": ["**"], "limit_docs": 1})
    assert load_corpus(cfg).scope_docs == [G]


def test_corpus_from_another_dataset_stops(make_config, dataset, tmp_path, capsys):
    make_config(dataset={"root": str(dataset)})
    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 0
    other = tmp_path / "other"
    shutil.copytree(dataset, other)
    make_config(dataset={"root": str(other)})
    capsys.readouterr()
    assert main(["--config", config_path(tmp_path), "g1"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("STOP: the corpus in") and "run g0 again" in err


def test_g0_setup_problems_exit_2(make_config, tmp_path, dataset, capsys):
    make_config(dataset={"root": str(tmp_path / "nothing")})
    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 2
    assert "nothing: folder does not exist" in capsys.readouterr().err
    make_config(dataset={"root": str(dataset), "holdout": str(tmp_path / "missing.jsonl")})
    assert main(["--config", config_path(tmp_path), "g0", "--no-env"]) == 2
    assert "dataset.holdout" in capsys.readouterr().err

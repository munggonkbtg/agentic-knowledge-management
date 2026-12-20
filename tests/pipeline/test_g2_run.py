"""run_g2 end to end with fixed section vectors (no torch, no model download): files, stats, resume, criterion."""

from __future__ import annotations

import csv
import json
from typing import Any

import numpy as np
import pytest

from depgraph.core.config import Config
from depgraph.core.errors import DepgraphError
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.core.layout import RunLayout
from depgraph.core.runrecord import wrong_stage_files
from depgraph.pipeline import g2_related
from depgraph.pipeline.g2_related import run_g2

# five sections in two documents; vectors chosen so cosines spread over the 0.9 threshold and the top-5 ranks
VECS = {
    "d1#a": [1.0, 0.0, 0.0],
    "d1#b": [0.95, 0.31, 0.0],
    "d1#c": [0.0, 1.0, 0.0],
    "d2#a": [0.9, 0.0, 0.43],
    "d2#b": [0.0, 0.0, 1.0],
}


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for doc in ("d1", "d2"):
        rows.append(
            {"node_id": doc, "node_type": "Document", "doc_id": doc, "heading_path": [doc.upper()], "text": "...",
             "content_hash": f"h-{doc}", "truncated_for_embedding": False}
        )  # fmt: skip
    for i, nid in enumerate(VECS):
        rows.append(
            {"node_id": nid, "node_type": "Section", "doc_id": nid[:2], "order": i, "heading_path": [nid[:2], nid],
             "text": f"text of {nid}", "content_hash": f"h-{nid}", "truncated_for_embedding": nid == "d1#c"}
        )  # fmt: skip
    return rows


@pytest.fixture
def g2_cfg(make_config) -> Config:
    cfg = make_config(related={"thresholds": [0.9, 0.95], "top_k": [1, 2], "load_criterion": "top_k:1",
                               "sample_per_band": 2})  # fmt: skip
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    return cfg


@pytest.fixture
def embed_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []
    by_text = {f"text of {nid}": v for nid, v in VECS.items()}

    def fake_embed(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
        calls.append(texts)
        v = np.array([by_text[t] for t in texts], dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True), {"device": "cpu", "dim": 3}

    monkeypatch.setattr(g2_related, "embed_texts", fake_embed)
    return calls


def test_run_g2_writes_embeddings_edges_sample_and_stats(g2_cfg: Config, embed_calls):
    stats = run_g2(g2_cfg)
    out = g2_cfg.out_dir
    ids = json.loads(RunLayout(out).embedding_ids.read_text(encoding="utf-8"))
    assert ids["node_ids"] == sorted(VECS) and ids["normalized"] is True
    assert np.load(RunLayout(out).embeddings).shape == (5, 3)
    edges = read_jsonl(out / "edges_related.jsonl")
    assert edges and all(e["source"] < e["target"] and e["directed"] is False for e in edges)
    assert stats["files"]["edges_related.jsonl"] == len(edges)
    assert stats["sections"] == 5 and stats["sections_truncated_for_embedding"] == 1 and stats["pairs_total"] == 10
    assert stats["truncated_sections"] == [["d1#c", None]]  # named, not just counted (fixture has no n_tokens_embed)
    assert stats["kept_rule"] == "cosine >= 0.90 or (cross_)top_k <= 2"
    assert set(stats["criteria"]) == {"cosine:0.90", "cosine:0.95", "top_k:1", "top_k:2", "mutual_top_k:1",
                                      "mutual_top_k:2", "cross_top_k:1", "cross_top_k:2", "top_k:1+cosine:0.90",
                                      "top_k:1+cosine:0.95", "top_k:2+cosine:0.90", "top_k:2+cosine:0.95"}  # fmt: skip
    assert stats["embedding"]["dim"] == 3 and stats["load_criterion"] == "top_k:1"
    with (out / "review" / "related_sample.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == stats["files"]["review/related_sample.csv"] and all(r["label"] == "" for r in rows)
    assert (
        json.loads((out / "stats" / "g2_related.json").read_text(encoding="utf-8"))["fingerprint"]
        == stats["fingerprint"]
    )


def test_run_g2_reuses_matching_embeddings_and_force_re_embeds(g2_cfg: Config, embed_calls):
    first = run_g2(g2_cfg)
    second = run_g2(g2_cfg)
    assert len(embed_calls) == 1 and "skipped" in second["embedding"]
    assert second["criteria"] == first["criteria"]
    run_g2(g2_cfg, force=True)
    assert len(embed_calls) == 2


def test_run_g2_records_its_files_and_embeds_again_when_they_were_changed(g2_cfg: Config, embed_calls):
    """The fingerprint is of the texts, so it cannot see a changed embeddings.npy."""
    lay = g2_cfg.layout
    run_g2(g2_cfg)
    good = lay.embeddings.read_bytes()
    assert wrong_stage_files(g2_cfg, "g2_related") == []
    np.save(lay.embeddings, np.load(lay.embeddings)[::-1])  # right shape, rows of other sections
    assert wrong_stage_files(g2_cfg, "g2_related") == [lay.rel(lay.embeddings)]
    run_g2(g2_cfg)
    assert len(embed_calls) == 2 and lay.embeddings.read_bytes() == good
    assert wrong_stage_files(g2_cfg, "g2_related") == []


def test_run_g2_unknown_load_criterion_stops_before_embedding_or_writing(make_config, embed_calls):
    """Before, G2 rewrote edges_related.jsonl and then stopped, so its stats no longer matched the file."""
    cfg = make_config(related={"thresholds": [0.9], "top_k": [2], "load_criterion": "top_k:7"})
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    with pytest.raises(DepgraphError, match=r"related.load_criterion 'top_k:7' is not one of"):
        run_g2(cfg)
    assert not (cfg.out_dir / "edges_related.jsonl").exists() and embed_calls == []

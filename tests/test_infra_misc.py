"""infra: embeddings helpers, dataset scope, run records, and the CLI parser (no models, no network)."""

from __future__ import annotations

import json
import logging

import numpy as np
import pytest

from depgraph.clients.embedding import VECTOR_KEYS, load_section_embeddings, normalise_rows
from depgraph.core.errors import DepgraphError
from depgraph.core.layout import RunLayout
from depgraph.core.runrecord import REPO, git_info, record_stage
from depgraph.ingest.corpus import select_docs
from depgraph.pipeline import cli

# ---------------------------------------------------------------- embedding


def test_normalise_rows_gives_unit_rows_in_float64():
    x = normalise_rows(np.array([[3.0, 4.0], [0.0, 2.0]], dtype=np.float32))
    assert x.dtype == np.float64 and np.allclose(np.linalg.norm(x, axis=1), 1.0)


def test_load_section_embeddings(tmp_path):
    with pytest.raises(DepgraphError, match="run g2 first"):
        load_section_embeddings(RunLayout(tmp_path))
    np.save(RunLayout(tmp_path).embeddings, np.array([[2.0, 0.0], [0.0, 5.0]], dtype=np.float32))
    RunLayout(tmp_path).embedding_ids.write_text(json.dumps({"node_ids": ["a#1", "b#1"]}), encoding="utf-8")
    row, emb = load_section_embeddings(RunLayout(tmp_path))
    assert row == {"a#1": 0, "b#1": 1}
    with pytest.raises(DepgraphError, match="run g2 again"):
        load_section_embeddings(RunLayout(tmp_path), ["a#1", "c#1"])
    assert emb[row["a#1"]] @ emb[row["b#1"]] == 0.0 and np.allclose(np.linalg.norm(emb, axis=1), 1.0)


def test_load_section_embeddings_stops_on_vectors_of_another_model(tmp_path, cfg):
    layout = RunLayout(tmp_path)
    np.save(layout.embeddings, np.eye(2, dtype=np.float32))
    same = {k: getattr(cfg.embedding, k) for k in VECTOR_KEYS}

    def ids(**change):
        layout.embedding_ids.write_text(json.dumps({**same, **change, "node_ids": ["a#1", "b#1"]}), encoding="utf-8")

    ids()
    assert load_section_embeddings(layout, (), cfg.embedding)[0] == {"a#1": 0, "b#1": 1}
    for change in ({"model": "intfloat/multilingual-e5-large"}, {"dtype": "float32"}, {"prefix": "query: "}):
        ids(**change)
        with pytest.raises(DepgraphError, match=f"{next(iter(change))} .* in the config.*run g2 again"):
            load_section_embeddings(layout, (), cfg.embedding)
        assert load_section_embeddings(layout)[0]  # without a config to compare against, no check
    old = {k: v for k, v in same.items() if k != "dtype"}  # written before dtype was recorded
    layout.embedding_ids.write_text(json.dumps({**old, "node_ids": ["a#1", "b#1"]}), encoding="utf-8")
    with pytest.raises(DepgraphError, match="dtype None there, 'auto' in the config"):
        load_section_embeddings(layout, (), cfg.embedding)


# ---------------------------------------------------------------- dataset scope


def test_select_docs_by_glob_sorted_and_limited():
    units = {
        u: {"unit_type": t, "doc_id": d}
        for u, t, d in [
            ("c/b", "document", "c/b"),
            ("c/a", "document", "c/a"),
            ("c/a#s", "section", "c/a"),
            ("x/z", "document", "x/z"),
        ]
    }
    assert select_docs(units, "", ["c/**"], None) == ["c/a", "c/b"]
    assert select_docs(units, "", ["c/**"], 1) == ["c/a"]
    assert select_docs(units, "c/", ["b", "z"], None) == ["c/b"]  # globs match the path after id_prefix
    assert select_docs(units, "", ["**"], None) == ["c/a", "c/b", "x/z"]


# ---------------------------------------------------------------- run records


@pytest.mark.real_git
def test_record_stage_merges_stages(cfg):
    record_stage(cfg, "g1", {"edges": 3})
    path = record_stage(cfg, "g2", {"files": 1})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["stages"]) == {"g1", "g2"} and data["stages"]["g1"]["edges"] == 3
    assert data["run_id"] == "test-run" and data["config"]["llm"]["model"] == "test-model:q4"
    assert data["dataset"]["commit"] is None  # not a git repo: recorded as unknown, not an error
    # the code's commit, even with the config in tmp_path (before: the config's grandparent folder, so None)
    assert data["code"]["commit"] == git_info(REPO)["commit"]


# ---------------------------------------------------------------- CLI


def test_help_lists_every_stage(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    for stage in ("g0", "g1", "g2", "g3", "g4", "g5", "check-llm", "ingest"):
        assert stage in out


def test_unknown_stage_is_a_usage_error():
    with pytest.raises(SystemExit) as e:
        cli.main(["--config", "x.yaml", "g9"])
    assert e.value.code == 2


def test_logging_setup_is_idempotent_and_scoped():
    cli._setup_logging()
    cli._setup_logging()
    log = logging.getLogger("depgraph")
    ours = [h for h in log.handlers if h.get_name() == cli._LOG_HANDLER]
    assert len(ours) == 1 and not log.propagate and log.level == logging.INFO
    assert logging.getLogger("httpx").level in (logging.NOTSET, logging.WARNING)  # library logs untouched

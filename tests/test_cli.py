"""The `depgraph` command end to end: exit codes and messages for each stage's setup problems and stop rules.

Every case drives a real condition (missing folder, missing input file, missing credentials) where it can, so the
tests pin behaviour, not exception class names. `run()` turns an escaping SystemExit into its process exit code,
the way the Python interpreter would (a string code prints the message and exits with 1).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from depgraph import cli
from depgraph.config import Config
from depgraph.infra.jsonl import write_jsonl


def run(argv: list[str], capsys: pytest.CaptureFixture) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) as the shell would see them."""
    try:
        code = cli.main(argv)
    except SystemExit as e:  # what the interpreter does with an uncaught SystemExit
        if isinstance(e.code, str):
            print(e.code, file=__import__("sys").stderr)
            code = 1
        else:
            code = e.code if isinstance(e.code, int) else 0
    out, err = capsys.readouterr()
    return code, out, err


def cfg_args(cfg: Config, *stage: str) -> list[str]:
    return ["--config", str(cfg.config_file), *stage]


def write_nodes(cfg: Config) -> None:
    rows: list[dict[str, Any]] = [
        {"node_id": "d1", "node_type": "Document", "doc_id": "d1", "heading_path": ["Pods"], "text": "..."},
        {"node_id": "d1#a", "node_type": "Section", "doc_id": "d1", "heading_path": ["Pods", "a"], "text": "x"},
    ]
    write_jsonl(cfg.out_dir / "nodes.jsonl", rows, None, "node_id")


# ---------------------------------------------------------------- setup problems -> exit 2


def test_g0_missing_dataset_folder_exits_2(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "g0", "--no-env"), capsys)
    assert code == 2 and err.startswith("STOP: dataset") and "docs/" in err


def test_g1_without_corpus_exits_2(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "g1"), capsys)
    assert code == 2 and "no corpus" in err and "run g0 first" in err


def test_ingest_missing_folder_exits_2(tmp_path: Path, capsys):
    code, _, err = run(["ingest", "--dataset", str(tmp_path / "nope"), "--out", str(tmp_path / "o")], capsys)
    assert code == 2 and err.startswith("STOP: dataset")


def test_g5_without_nodes_exits_2(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "g5"), capsys)
    assert code == 2 and "nodes.jsonl not found" in err


def test_g5_without_credentials_exits_2(cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch):
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    write_nodes(cfg)
    code, _, err = run(cfg_args(cfg, "g5"), capsys)
    assert code == 2 and "not set in .env" in err


# ---------------------------------------------------------------- DepgraphError("STOP ...") -> exit 2
# (exit 1 until decision 60: an input that is missing or wrong is a setup problem like the others)


@pytest.mark.parametrize("stage", ["g2", "g3", "g4"])
def test_stage_without_nodes_stops_with_message(cfg: Config, capsys, stage: str):
    code, _, err = run(cfg_args(cfg, stage), capsys)
    assert code == 2 and "STOP: nodes.jsonl not found; run g1 first" in err


def test_model_check_unknown_variant_stops(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "model-check-run", "--variant", "nope"), capsys)
    assert code == 2 and "STOP: variant 'nope' not in model_check.variants" in err


def test_model_check_report_without_results_stops(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "model-check-report"), capsys)
    assert code == 2 and "STOP: no results in" in err


def test_no_config_stops(capsys, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DEPGRAPH_CONFIG", raising=False)
    code, _, err = run(["g1"], capsys)
    assert code == 2 and "no config given" in err


# ---------------------------------------------------------------- stop rules and checks -> exit 3 / 4


@pytest.mark.parametrize(("stage", "module", "func", "exit_code", "phrase"), [
    ("g3", "g3_depends_within", "run_g3", 3, "parse failures or missing evidence"),
    ("g4", "g4_depends_cross", "run_g4", 3, "parse failures or missing evidence"),
    ("g4", "g4_depends_cross", "run_g4", 4, "post-G4 checkpoint"),
])  # fmt: skip
def test_stop_rules_map_to_exit_codes(
    cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch, stage, module, func, exit_code, phrase
):
    import importlib

    from depgraph.errors import StopRuleError

    def stop(*a: Any, **k: Any) -> dict:
        raise StopRuleError(f"STOP: {phrase}; see x", exit_code)

    monkeypatch.setattr(importlib.import_module(f"depgraph.pipeline.{module}"), func, stop)
    code, _, err = run(cfg_args(cfg, stage), capsys)
    assert code == exit_code and err.startswith("STOP: ") and phrase in err


def test_g5_failed_checks_exit_3(cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch):
    from depgraph.errors import CheckFailed
    from depgraph.pipeline import g5_neo4j

    def fail(_: Config) -> dict:
        raise CheckFailed("STOP: Neo4j checks failed; see x")

    monkeypatch.setattr(g5_neo4j, "run_g5", fail)
    code, _, err = run(cfg_args(cfg, "g5"), capsys)
    assert code == 3 and "Neo4j checks failed" in err


# ---------------------------------------------------------------- success paths


def test_long_summary_is_printed_whole(cfg: Config, capsys, monkeypatch):
    """D2 / decision 60: no cut at 6000 characters, so stdout is always valid JSON."""
    from depgraph.pipeline import g3_depends_within

    big = {"stage": "G3", "rows": ["x" * 100] * 200}
    monkeypatch.setattr(g3_depends_within, "run_g3", lambda _: big)
    code, out, _ = run(cfg_args(cfg, "g3"), capsys)
    assert code == 0 and len(out) > 6000 and json.loads(out) == big


def test_successful_stage_prints_json_summary_without_environment(cfg: Config, capsys, monkeypatch):
    from depgraph.pipeline import g3_depends_within

    monkeypatch.setattr(g3_depends_within, "run_g3", lambda _: {"stage": "G3", "edges": 2, "environment": {"x": 1}})
    code, out, _ = run(cfg_args(cfg, "g3"), capsys)
    assert code == 0 and json.loads(out) == {"stage": "G3", "edges": 2}


def test_parity_check_exit_codes(tmp_path: Path, capsys):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        for name in ("documents.jsonl", "units.jsonl", "edges.jsonl"):
            (d / name).write_text("", encoding="utf-8")
    code, out, _ = run(["parity-check", "--corpus", str(a), "--against", str(b)], capsys)
    assert code == 0 and json.loads(out)["identical"] is True
    (b / "documents.jsonl").write_text('{"doc_id": "x"}\n', encoding="utf-8")
    code, _, _ = run(["parity-check", "--corpus", str(a), "--against", str(b)], capsys)
    assert code == 3


def test_model_check_sheet_and_extend_dispatch(cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch):
    from depgraph.model_check import sheet

    seen: list[Any] = []
    monkeypatch.setattr(sheet, "build_sheet", lambda c, d, r: seen.append(("sheet", r)) or {"ok": 1})
    monkeypatch.setattr(sheet, "build_extra_sheet", lambda c, d: seen.append(("extend",)) or {"ok": 2})
    assert run(cfg_args(cfg, "model-check-sheet", "--reviewers", "r1, r2"), capsys)[0] == 0
    assert run(cfg_args(cfg, "model-check-extend"), capsys)[0] == 0
    assert seen == [("sheet", ["r1", "r2"]), ("extend",)]


def test_misspelled_config_key_is_a_setup_error(make_config, capsys):
    """A bad config key is a setup problem: exit 2 and the key named, no traceback (refactor T1)."""
    cfg = make_config()
    text = Path(cfg.config_file).read_text(encoding="utf-8").replace("seed: 13", "seed: 13\nsede: 1")
    Path(cfg.config_file).write_text(text, encoding="utf-8")
    code, _, err = run(cfg_args(cfg, "g1"), capsys)
    assert code == 2 and err.startswith("STOP: config test.yaml is invalid") and "sede: Extra inputs" in err
    assert "Traceback" not in err


def test_debug_shows_the_traceback(cfg: Config, capsys):
    """--debug lets the error escape, so the interpreter prints the full traceback."""
    from depgraph.errors import DepgraphError

    with pytest.raises(DepgraphError, match="run g1 first"):
        cli.main(["--debug", *cfg_args(cfg, "g3")])


@pytest.mark.parametrize(("flag", "level"), [([], "INFO"), (["--verbose"], "DEBUG")])
def test_verbose_turns_on_debug_logging(cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch, flag, level):
    import logging

    from depgraph.pipeline import g3_depends_within

    monkeypatch.setattr(g3_depends_within, "run_g3", lambda _: {"stage": "G3"})
    code, out, _ = run([*flag, *cfg_args(cfg, "g3")], capsys)
    assert code == 0 and json.loads(out) == {"stage": "G3"}  # stdout stays the JSON summary
    assert logging.getLevelName(logging.getLogger("depgraph").level) == level

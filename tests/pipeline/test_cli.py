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

from depgraph.core.config import Config
from depgraph.core.files import write_jsonl
from depgraph.pipeline import cli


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


def test_g1_without_corpus_exits_2(cfg: Config, capsys):
    code, _, err = run(cfg_args(cfg, "g1"), capsys)
    assert code == 2 and "no corpus" in err and "run g0 first" in err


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


def test_no_config_stops(capsys, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DEPGRAPH_CONFIG", raising=False)
    code, _, err = run(["g1"], capsys)
    assert code == 2 and "no config given" in err


# ---------------------------------------------------------------- stop rules and checks -> exit 3 / 4


@pytest.mark.parametrize(("stage", "module", "func", "error", "exit_code", "phrase"), [
    ("g4", "g4_depends_cross", "run_g4", "StopRuleError", 3, "parse failures or missing evidence"),
    ("g4", "g4_depends_cross", "run_g4", "StopRuleError", 4, "post-G4 checkpoint"),
    ("g5", "g5_neo4j", "run_g5", "CheckFailed", 3, "Neo4j checks failed"),
])  # fmt: skip
def test_stop_rules_and_failed_checks_map_to_exit_codes(
    cfg: Config, capsys, monkeypatch: pytest.MonkeyPatch, stage, module, func, error, exit_code, phrase
):
    import importlib

    from depgraph.core.errors import CheckFailed, StopRuleError

    def stop(*a: Any, **k: Any) -> dict:
        if error == "CheckFailed":
            raise CheckFailed(f"STOP: {phrase}; see x")
        raise StopRuleError(f"STOP: {phrase}; see x", exit_code)

    monkeypatch.setattr(importlib.import_module(f"depgraph.pipeline.{module}"), func, stop)
    code, _, err = run(cfg_args(cfg, stage), capsys)
    assert code == exit_code and err.startswith("STOP: ") and phrase in err


# ---------------------------------------------------------------- success paths


def test_successful_stage_prints_the_whole_json_summary_without_environment(cfg: Config, capsys, monkeypatch):
    """D2 / decision 60: no cut at 6000 characters, so stdout is always valid JSON; `environment` is left out."""
    from depgraph.pipeline import g3_depends_within

    big = {"stage": "G3", "rows": ["x" * 100] * 200}
    monkeypatch.setattr(g3_depends_within, "run_g3", lambda _: {**big, "environment": {"x": 1}})
    code, out, _ = run(cfg_args(cfg, "g3"), capsys)
    assert code == 0 and len(out) > 6000 and json.loads(out) == big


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
    from depgraph.core.errors import DepgraphError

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

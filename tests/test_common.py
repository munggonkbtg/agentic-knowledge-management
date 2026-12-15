"""common: node loading, the stop rule, progress lines and stats files."""

from __future__ import annotations

import json
import logging
import time

import pytest

from depgraph.core.errors import DepgraphError, SetupError
from depgraph.shared import files
from depgraph.shared.common import (
    PROGRESS_EVERY,
    load_nodes,
    progress,
    sections_of,
    write_stage_stats,
)
from depgraph.shared.depends import stop_check_at, stop_rule_hit
from depgraph.shared.files import replace_file, write_jsonl


def test_load_nodes_stops_before_g1(cfg):
    with pytest.raises(DepgraphError, match="run g1 first") as e:
        load_nodes(cfg)
    assert e.value.exit_code == 2
    with pytest.raises(SetupError):  # G5 reports it as a setup problem (exit code 2)
        load_nodes(cfg, error=SetupError)


def test_load_nodes_and_sections(cfg):
    rows = [
        {"node_id": "b#2", "node_type": "Section"},
        {"node_id": "a", "node_type": "Document"},
        {"node_id": "a#1", "node_type": "Section"},
    ]
    write_jsonl(cfg.out_dir / "nodes.jsonl", rows, None, "node_id")
    nodes = load_nodes(cfg)
    assert list(nodes) == ["a", "a#1", "b#2"]
    assert [s["node_id"] for s in sections_of(nodes)] == ["a#1", "b#2"]


def _rates(parse: float, evidence: float) -> dict:
    return {"calls": 4, "parse_error_rate": parse, "evidence_missing_rate": evidence}


def test_stop_rule(cfg):  # conftest: stop_max_rate 0.25 after 4 calls
    assert stop_rule_hit(_rates(0.25, 0.25), cfg, 4) is None  # at the limit: go on
    hit = stop_rule_hit(_rates(0.5, 0.0), cfg, 4)
    assert hit == {"after_calls": 4, "limit": 0.25, **_rates(0.5, 0.0)}
    assert stop_rule_hit(_rates(0.0, 0.5), cfg, 4) is not None


def test_stop_check_at_covers_steps_with_fewer_calls(cfg):  # conftest: stop_check_calls 4
    assert stop_check_at(10, cfg) == 4
    assert stop_check_at(2, cfg) == 2  # decision 60: checked after the last call instead of never
    assert stop_check_at(0, cfg) == 0


def test_progress_lines(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger="depgraph")
    t0 = time.perf_counter()
    n = PROGRESS_EVERY + 3
    for k in range(1, n + 1):
        progress("g3", k, n, t0, "2 edges, ")
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 2  # at PROGRESS_EVERY and at the last call
    assert lines[0].startswith(f"[g3] {PROGRESS_EVERY}/{n} calls, 2 edges, ") and lines[0].endswith("s")


def test_write_stage_stats_writes_both_files(cfg):
    write_stage_stats(cfg, "g3_depends_within", "stats_g3", {"edges": 1})
    for path in (cfg.out_dir / "stats" / "g3_depends_within.json", cfg.run_dir / "stats_g3.json"):
        assert json.loads(path.read_text(encoding="utf-8")) == {"edges": 1}


def test_stop_rule_refuses_rates_without_a_known_key(cfg):
    with pytest.raises(ValueError, match="none of"):
        stop_rule_hit({"parse_err_rate": 0.9}, cfg, 4)
    assert stop_rule_hit({"parse_error_rate": 0.5}, cfg, 4) is not None  # def-use: parse errors only


def test_replace_file_waits_while_the_target_is_held(tmp_path, monkeypatch):
    # Windows refuses os.replace while a reader has the target open (WinError 5): wait and try again, then give up
    real, fails = files.os.replace, iter([True, True])
    monkeypatch.setattr(files.time, "sleep", lambda _: None)

    def flaky(src, dst):
        if next(fails, False):
            raise PermissionError(5, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(files.os, "replace", flaky)
    (tmp_path / "t.tmp").write_text("new", encoding="utf-8")
    replace_file(tmp_path / "t.tmp", tmp_path / "t.json")
    assert (tmp_path / "t.json").read_text(encoding="utf-8") == "new"

    monkeypatch.setattr(files.os, "replace", lambda *_: (_ for _ in ()).throw(PermissionError(5, "held")))
    with pytest.raises(PermissionError):
        replace_file(tmp_path / "t.tmp", tmp_path / "t.json")

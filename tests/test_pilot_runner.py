"""experiments/run_pilot.py: the resumable loop and what it records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import run_pilot

EVENTS = [{"event_id": f"e{i}"} for i in range(4)]
SETTINGS = {"code_commit": "abc", "seed": 13, "edge_types": ["REFERENCES"], "classifier": False}


def _process(seen: list[str]):
    def process(event: dict[str, Any]) -> dict[str, Any]:
        seen.append(event["event_id"])
        return {"event_id": event["event_id"], "affected": []}

    return process


def test_stops_and_continues_with_the_remaining_events(tmp_path: Path) -> None:
    seen: list[str] = []
    first = run_pilot.run_events(EVENTS, tmp_path, SETTINGS, _process(seen), limit=2)
    assert [r["event_id"] for r in first] == ["e0", "e1"]
    lines = run_pilot.run_events(EVENTS, tmp_path, SETTINGS, _process(seen))
    assert seen == ["e0", "e1", "e2", "e3"]  # each event once
    assert [r["event_id"] for r in lines] == ["e0", "e1", "e2", "e3"]
    assert json.loads((tmp_path / "run.json").read_text())["settings"] == SETTINGS
    assert run_pilot.run_events(EVENTS, tmp_path, SETTINGS, _process(seen)) == lines and len(seen) == 4


def test_a_crash_keeps_the_finished_events(tmp_path: Path) -> None:
    def process(event: dict[str, Any]) -> dict[str, Any]:
        if event["event_id"] == "e2":
            raise RuntimeError("boom")
        return {"event_id": event["event_id"], "affected": []}

    with pytest.raises(RuntimeError):
        run_pilot.run_events(EVENTS, tmp_path, SETTINGS, process)
    seen: list[str] = []
    run_pilot.run_events(EVENTS, tmp_path, SETTINGS, _process(seen))
    assert seen == ["e2", "e3"]


def test_other_settings_are_refused(tmp_path: Path) -> None:
    run_pilot.run_events(EVENTS, tmp_path, SETTINGS, _process([]), limit=1)
    with pytest.raises(SystemExit, match="other settings \\(edge_types, seed\\)"):
        run_pilot.run_events(EVENTS, tmp_path, {**SETTINGS, "seed": 14, "edge_types": ["RELATED"]}, _process([]))


def test_no_classifier_flag_and_defaults() -> None:
    a = run_pilot.build_parser().parse_args(
        [
            "run",
            "--config",
            "c.yaml",
            "--pilot",
            "p",
            "--out",
            "o",
            "--no-classifier",
            "--edge-types",
            "REFERENCES,RELATED",
        ]
    )
    assert a.no_classifier and a.edge_types == ["REFERENCES", "RELATED"] and a.split == "dev" and a.depth == 2
    with pytest.raises(SystemExit):
        run_pilot.build_parser().parse_args(["run", "--config", "c", "--pilot", "p", "--out", "o", "--split", "all"])

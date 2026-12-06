"""Model check runner and report, end to end on a tiny run.

- run_variant: a fake LLM server answers per pair; checks the result file, the def-use timing rows, that repeat 0
  shares the pipeline cache and that repeats do not.
- build_report + render_md: fixed result files (fixed seconds and tokens) -> report.json / report.md compared with
  a committed snapshot (tests/fixtures/model_check_report/), so any change in scoring, estimates or layout shows up.
  To accept an intended change, rerun with UPDATE_SNAPSHOTS=1 and review the diff.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import chat_answer
from depgraph.config import Config
from depgraph.errors import DepgraphError
from depgraph.infra import llm
from depgraph.infra.jsonl import read_jsonl, write_jsonl
from depgraph.model_check.run import build_report, run_variant

SNAP = Path(__file__).parent / "fixtures" / "model_check_report"
TEXTS = {
    "d1#a": "A Pod is the smallest deployable unit of computing in Kubernetes.",
    "d1#b": "Set the restartPolicy of every Pod to OnFailure for batch work.",
    "d1#c": "Pods share network namespaces and storage volumes with each other.",
    "d2#a": "A Deployment manages Pods through ReplicaSets on your behalf.",
    "d2#b": "Scale a Deployment by changing its replicas field to a new value.",
}
PAIRS = [
    {"pair_id": "mc-01", "group": "g3_window", "source": "d1#b", "target": "d1#a"},
    {"pair_id": "mc-02", "group": "g3_window", "source": "d1#c", "target": "d1#a"},
    {"pair_id": "mc-03", "group": "g4_candidate", "source": "d2#a", "target": "d1#a", "matched_term": "Pod"},
    {"pair_id": "mc-04", "group": "g4_candidate", "source": "d2#b", "target": "d1#b", "matched_term": "Pod"},
    {"pair_id": "mc-05", "group": "random", "source": "d2#b", "target": "d1#c"},
]
LABELS = {"mc-01": "yes", "mc-02": "no", "mc-03": "yes", "mc-04": "no", "mc-05": "unsure"}


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [
        {"node_id": d, "node_type": "Document", "doc_id": d, "heading_path": [t], "text": "..."}
        for d, t in (("d1", "Pods"), ("d2", "Deployments"))
    ]
    for i, (nid, text) in enumerate(TEXTS.items()):
        rows.append({"node_id": nid, "node_type": "Section", "doc_id": nid[:2], "order": i,
                     "heading_path": [nid[:2], nid], "text": text})  # fmt: skip
    return rows


def _write_sheet(path: Path, labels: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["pair_id", "label"])
        w.writeheader()
        w.writerows({"pair_id": k, "label": v} for k, v in labels.items())


@pytest.fixture
def mc_cfg(make_config) -> Config:
    cfg = make_config(
        model_check={
            "max_hours": 0.001,
            "variants": {"off": {"temperature": 0.7}, "on": {"thinking": True, "reasoning_effort": "low"}},
        }
    )
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    write_jsonl(cfg.paths.model_check / "pairs.jsonl", PAIRS, None, "pair_id")
    return cfg


class FakeServer:
    """yes with exact quotes for mc-01 and mc-03's sections, no otherwise; def-use gets an empty JSON lists answer."""

    def __init__(self) -> None:
        self.posts = 0

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.posts += 1
        user = json["messages"][1]["content"]
        if "<<<SECTION" in user:
            content = '{"defines": [], "uses": []}'
        else:
            a = next(t for t in TEXTS.values() if f"<<<A\n{t}" in user)
            b = next(t for t in TEXTS.values() if f"<<<B\n{t}" in user)
            yes = (a, b) in ((TEXTS["d1#b"], TEXTS["d1#a"]), (TEXTS["d2#a"], TEXTS["d1#a"]))
            content = __import__("json").dumps(
                {"depends": "yes" if yes else "no", "reason": "r", "evidence_a": a[:25], "evidence_b": b[:25]}
            )
        return httpx.Response(200, json=chat_answer(content), request=httpx.Request("POST", url))

    def close(self) -> None:
        pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer()
    monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: fake)
    return fake


def test_run_variant_writes_results_and_reuses_the_cache(mc_cfg: Config, server: FakeServer):
    stats = run_variant(mc_cfg, "off")
    path = mc_cfg.paths.model_check / "results" / "off_r0.json"
    res = json.loads(path.read_text(encoding="utf-8"))
    assert [p["pair_id"] for p in res["pairs"]] == [p["pair_id"] for p in PAIRS]
    assert {p["pair_id"]: p["outcome"] for p in res["pairs"]} == {
        "mc-01": "edge", "mc-02": "no", "mc-03": "edge", "mc-04": "no", "mc-05": "no",
    }  # fmt: skip
    assert len(res["def_use"]) == 4 and all(d["parse_ok"] for d in res["def_use"])  # one per distinct source
    assert res["settings"]["temperature"] == 0.7 and set(res["prompts"]) == {"counterfactual", "def_use"}
    assert stats["variant"] == "off" and server.posts == 9
    run_variant(mc_cfg, "off")  # repeat 0 again: every answer from the cache
    assert server.posts == 9
    run_variant(mc_cfg, "off", repeat=1)  # a repeat has its own seed and cache entries
    assert server.posts == 18 and (mc_cfg.paths.model_check / "results" / "off_r1.json").exists()


def test_run_variant_stops_when_pair_sections_are_missing(mc_cfg: Config, server: FakeServer):
    write_jsonl(mc_cfg.out_dir / "nodes.jsonl", _nodes()[:3], None, "node_id")
    with pytest.raises(DepgraphError, match="pair sections not in"):
        run_variant(mc_cfg, "off")


# ---------------------------------------------------------------- report snapshot


def _result(variant: str, repeat: int, outcomes: dict[str, str], secs: float, settings: dict[str, Any]) -> dict:
    pairs = [
        {"pair_id": p["pair_id"], "group": p["group"], "outcome": outcomes[p["pair_id"]], "answer": "x",
         "evidence_a_found": True, "evidence_b_found": True, "reason": "r", "prompt_tokens": 900 + i,
         "completion_tokens": 40 + i, "seconds": secs + i / 10, "thinking_chars": 0 if variant == "off" else 1200,
         "done_reason": "length" if outcomes[p["pair_id"]] == "parse_error" else "stop", "cache_hit": False,
         "llm_call_id": f"k{i}"}
        for i, p in enumerate(PAIRS)
    ]  # fmt: skip
    du = [{"node_id": s, "parse_ok": True, "prompt_tokens": 500, "completion_tokens": 30, "seconds": secs / 2,
           "thinking_chars": 0, "cache_hit": False} for s in sorted({p["source"] for p in PAIRS})]  # fmt: skip
    return {"variant": variant, "repeat": repeat, "settings": settings, "prompts": {}, "created_at": "t",
            "wall_seconds": 1.0, "pairs": pairs, "def_use": du}  # fmt: skip


def _report_inputs(cfg: Config) -> Path:
    mc = cfg.paths.model_check
    base = {"model": "m", "thinking": False, "reasoning_effort": None, "temperature": 0.7, "top_p": 0.8, "top_k": 20,
            "max_tokens": 256}  # fmt: skip
    on = {**base, "thinking": True, "reasoning_effort": "low", "temperature": 1.0}
    o0 = {"mc-01": "edge", "mc-02": "no", "mc-03": "yes_evidence_missing", "mc-04": "edge", "mc-05": "no"}
    o1 = {**o0, "mc-02": "edge"}
    n0 = {"mc-01": "edge", "mc-02": "unsure", "mc-03": "edge", "mc-04": "no", "mc-05": "parse_error"}
    for name, r in (("off_r0", _result("off", 0, o0, 2.0, base)), ("off_r1", _result("off", 1, o1, 2.0, base)),
                    ("on_r0", _result("on", 0, n0, 60.0, on))):  # fmt: skip
        (mc / "results").mkdir(parents=True, exist_ok=True)
        (mc / "results" / f"{name}.json").write_text(json.dumps(r), encoding="utf-8")
    _write_sheet(mc / "sheet_r1.csv", LABELS)
    _write_sheet(mc / "sheet_r2.csv", {**LABELS, "mc-02": "yes"})
    _write_sheet(mc / "sheet.csv", {k: v for k, v in LABELS.items() if k != "mc-04"})
    _write_sheet(mc / "batch2_sheet.csv", {"mc-04": "no"})
    cands = cfg.out_dir / "candidates.jsonl"
    cands.write_text("".join(json.dumps({"x": i}) + "\n" for i in range(7)), encoding="utf-8")
    return cands


def test_report_matches_snapshot(mc_cfg: Config):
    cands = _report_inputs(mc_cfg)
    report = build_report(mc_cfg, cands)
    mc = mc_cfg.paths.model_check
    got_json = {k: v for k, v in report.items() if k != "created_at"}
    got_json["pipeline_sizes"]["candidates_file"] = "<candidates.jsonl>"
    got_md = (mc / "report.md").read_text(encoding="utf-8")
    got_md = "\n".join(line for line in got_md.splitlines() if not line.startswith("Generated "))
    got_md = got_md.replace(str(cands), "<candidates.jsonl>")
    if os.environ.get("UPDATE_SNAPSHOTS"):
        SNAP.mkdir(parents=True, exist_ok=True)
        (SNAP / "report.json").write_text(
            json.dumps(got_json, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        (SNAP / "report.md").write_text(got_md + "\n", encoding="utf-8", newline="\n")
    assert got_json == json.loads((SNAP / "report.json").read_text(encoding="utf-8"))
    assert got_md + "\n" == (SNAP / "report.md").read_text(encoding="utf-8")
    assert json.loads((mc / "report.json").read_text(encoding="utf-8"))["variants"].keys() == {"off", "on"}


def test_report_without_labels_scores_nothing(mc_cfg: Config):
    cands = _report_inputs(mc_cfg)
    for p in mc_cfg.paths.model_check.glob("*sheet*.csv"):
        p.unlink()
    report = build_report(mc_cfg, cands)
    assert report["gold"]["source"] == "none: no labels yet" and report["stop_rules"]["all_below"] is None
    assert all(v["score"] is None for v in report["variants"].values())


def test_pairs_file_is_the_one_read(mc_cfg: Config):
    assert [p["pair_id"] for p in read_jsonl(mc_cfg.paths.model_check / "pairs.jsonl")] == list(LABELS)

"""The phase-8 experiment runner (experiments/upload_modes/experiment.py) end to end on a tiny dataset.

Every stage runs for real in this process through the depgraph CLI (G5 excepted: no Neo4j), with a fake LLM
server that reads the section blocks of the two prompts and fake vectors. Mode A goes through UploadService.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
import yaml

from conftest import BASE_CONFIG, _merge, chat_answer, fake_tokenizer, isolate
from depgraph import g2_related, g4_depends_cross
from depgraph.core.config import Config, load_config
from depgraph.shared import llm
from depgraph.shared.files import read_jsonl
from upload_modes import local_update
from upload_modes.experiment import (
    Runner,
    cumulative_sequence,
    in_process_stage,
    precision_recall,
    prepare,
    select_events,
    within_hops,
    write_report,
)

DOCS = {
    "concepts/pods.md": "# Pods\n\n## What is a Pod\n\nA Pod is the smallest unit that runs containers on a node.\n\n"
    "## Pod lifecycle\n\nEvery Pod moves through phases while the kubelet watches its containers.\n",
    "concepts/deployments.md": "# Deployments\n\n## Overview\n\nA Deployment is a controller that keeps a set of Pod "
    "replicas running.\n\n## Scaling\n\nScale a Deployment by changing the number of replicas it keeps.\n",
    "concepts/services.md": "# Services\n\n## Basics\n\nA Service is a stable address in front of a group of Pod "
    "endpoints.\n",
    "tasks/outside.md": "# Outside\n\n## Note\n\nThis page is outside the scope of the run entirely.\n",
}
EVENTS = [  # event_id, upload_as, dest, text
    ("ev1", "new_knowledge", "concepts/kubelet.md",
     "# Kubelet\n\n## Role\n\nA kubelet is the node agent that starts each Pod and reports its status.\n"),
    ("ev2", "existing_knowledge_update", "concepts/pods.md",
     "# Pods\n\n## What is a Pod\n\nA Pod is the smallest unit that runs containers on a node.\n\n"
     "## Pod lifecycle\n\nEvery Pod moves through phases; the kubelet restarts failed containers in it.\n"),
    ("ev3", "new_knowledge", "concepts/kubelet.md",
     "# Kubelet\n\n## Role\n\nA kubelet is the agent on every node that runs each Pod for the cluster.\n"),
    ("ev4", "new_knowledge", "tasks/elsewhere.md", "# Elsewhere\n\n## Note\n\nOutside the scope of the run.\n"),
]  # fmt: skip
VOCAB = ("Pod", "Deployment", "Service", "kubelet", "node")
BLOCK = re.compile(r"<<<(SECTION|A|B)\n(.*?)\n(?:SECTION|A|B)>>>", re.S)


def _terms(text: str) -> tuple[list[str], list[str]]:
    defines = [w for w in VOCAB if re.search(rf"\bA {w} is\b", text)]
    uses = [w for w in VOCAB if w not in defines and re.search(rf"\b{w}\b", text)]
    return defines, uses


class FakeServer:
    def __init__(self) -> None:
        self.chats = 0

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.chats += 1
        blocks = dict((k, v.strip()) for k, v in BLOCK.findall(json["messages"][1]["content"]))
        if "SECTION" in blocks:
            d, u = _terms(blocks["SECTION"])
            content = _dumps({"defines": d, "uses": u})
        else:
            a, b = blocks["A"], blocks["B"]
            yes = set(_terms(a)[1]) & set(_terms(b)[0])
            content = _dumps(
                {"depends": "yes" if yes else "no", "evidence_a": a[:30], "evidence_b": b[:30], "reason": "t"}
            )
        return httpx.Response(200, json=chat_answer(content), request=httpx.Request("POST", url))

    def close(self) -> None:
        pass


def _dumps(obj: Any) -> str:
    return json.dumps(obj)


def fake_embed(cfg: Config, texts: list[str], cache_dir: Path | None = None) -> tuple[np.ndarray, dict[str, Any]]:
    rows = []
    for t in texts:
        seed = int(hashlib.sha256(t.encode()).hexdigest()[:8], 16)
        v = np.random.default_rng(seed).normal(size=16)
        rows.append(v / np.linalg.norm(v))
    vecs = np.stack(rows).astype(np.float32) if rows else np.zeros((0, 16), np.float32)
    return vecs, {"encode_seconds": 0.01 * len(texts), "texts": len(texts), "cached": 0, "embedded": len(texts)}


def stage(config_file: Path, name: str, args: list[str]) -> int:
    return 0 if name == "g5" else in_process_stage(config_file, name, args)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory):
    """The source pages, the incoming events and the config, once per module (no stage has run yet)."""
    root = tmp_path_factory.mktemp("experiment")
    source = root / "source"
    for rel, text in DOCS.items():
        (source / "docs" / rel).parent.mkdir(parents=True, exist_ok=True)
        (source / "docs" / rel).write_text(text, encoding="utf-8")
    incoming = root / "incoming"
    incoming.mkdir()
    with (incoming / "index.jsonl").open("w", encoding="utf-8") as idx:
        for eid, kind, dest, text in EVENTS:
            folder = incoming / kind / "synthetic" / eid
            folder.mkdir(parents=True)
            (folder / "document.md").write_text(text, encoding="utf-8")
            flag = ["concepts/pods.md#pods/pod-lifecycle#p1", "concepts/missing.md#x#p1"] if eid == "ev1" else []
            exp = {"document_path_in_kb": f"kubernetes/docs/{dest}", "must_flag_units": flag}
            (folder / "expected.json").write_text(json.dumps(exp), encoding="utf-8")
            row = {"event_id": eid, "upload_as": kind, "split": "dev", "expected_classification": None,
                   "label_quality": "test", "folder": f"incoming_documents/{kind}/synthetic/{eid}"}  # fmt: skip
            idx.write(json.dumps(row) + "\n")
    raw = _merge(
        BASE_CONFIG,
        {
            "dataset": {"root": "work/dataset", "versions": "work/dataset/_kb/versions.jsonl"},
            "upload": {"enabled": True},
            "related": {"thresholds": [0.9], "top_k": [2], "load_criterion": "top_k:2"},
            "paths": {"output": "work/output", "runs": "work/runs", "cache": "work/cache"},
        },
    )
    config_file = root / "config" / "test.yaml"
    config_file.parent.mkdir()
    config_file.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return root, source, incoming, config_file


@pytest.fixture(scope="module")
def setup(world):
    """The base built once: Runner.run restores it before and after every run, so the run tests can share it."""
    _, source, incoming, config_file = world
    with pytest.MonkeyPatch.context() as mp:
        isolate(mp)
        fake_tokenizer(mp)  # loading the real embedding tokenizer takes ~30 s
        cfg = load_config(config_file)
        for mod in (g2_related, g4_depends_cross, local_update):
            mp.setattr(mod, "embed_texts", fake_embed)
        server = FakeServer()
        mp.setattr(llm.httpx, "Client", lambda timeout, headers: server)
        base = prepare(cfg, source, stage)
        runner = Runner(cfg, stage, {"neo4j_check": lambda c: {"ok": True}, "llm_check": lambda c: {"ok": True}})
        yield cfg, runner, incoming, base, server


def test_select_events_keeps_the_run_scope(world):
    _, _, incoming, _ = world
    events = select_events(incoming, "dev", BASE_CONFIG["scope"]["include"])
    assert [e.event_id for e in events] == ["ev1", "ev2", "ev3"]  # ev4 is outside concepts/**
    assert [e.event_id for e in cumulative_sequence(events)] == ["ev1", "ev2"]  # ev3 rewrites ev1's page
    assert events[0].dest_path == "concepts/kubelet.md" and events[1].upload_as == "existing_knowledge_update"


def test_prepare_builds_the_base_and_snapshot(setup):
    _, runner, _, base, server = setup
    assert (runner.work.base / "dataset" / "docs" / "concepts" / "pods.md").exists()
    assert (runner.work.base / "cache" / "llm.sqlite").exists() and server.chats > 0
    assert base["sections"] == 8 and base["llm"]["g3"]["calls"] > 0  # concepts/** only: 3 pages, 8 sections


def test_independent_events(setup, tmp_path: Path):
    cfg, runner, incoming, base, _ = setup
    events = select_events(incoming, "dev", cfg.scope.include)
    rows = runner.run(events, "independent", tmp_path / "results", stop_after=2)  # ev3 repeats ev1's path
    assert [r["event_id"] for r in rows] == ["ev1", "ev2"]
    for r in rows:
        assert r["a_check"]["ok"], r["a_check"]  # criterion 7: A equals a continuous g0-g4 run
        assert r["rollback_ok"] is True
        assert r["compare"]["depends_within"]["precision"] in (None, 1.0)
        assert r["compare"]["depends_within"]["recall"] in (None, 1.0)
    ev1 = rows[0]
    assert ev1["b_change"] == {"sections_changed": 2, "sections_removed": 0, "documents_changed": 1}
    mf = ev1["must_flag"]  # one unit in pods.md, one in a page that does not exist
    assert (mf["units"], mf["sections_in_graph"], mf["units_left_out"]) == (2, 1, 1)
    assert mf["reached_b"] <= mf["sections_in_graph"] and mf["reached_a"] <= mf["sections_in_graph"]
    # the kubelet page is new: A asked for its def-use and window pairs; C would ask everything again
    a_cost, c_cost = ev1["costs"]["a"], ev1["costs"]["c"]
    assert a_cost["llm_new"]["g4_def_use"] == 2 and sum(c_cost["llm"].values()) >= sum(a_cost["llm_new"].values())
    assert ev1["costs"]["b"]["llm_new"]["g4_def_use"] == 2
    # the working folder is back at the base after the run
    assert not (cfg.dataset.root / "docs" / "concepts" / "kubelet.md").exists()
    report = write_report(tmp_path / "results", base).read_text(encoding="utf-8")
    assert "## Independent (2 events)" in report and "| depends_cross |" in report


def test_cumulative_sequence_builds_on_b(setup, tmp_path: Path):
    cfg, runner, incoming, *_ = setup
    events = cumulative_sequence(select_events(incoming, "dev", cfg.scope.include))
    rows = runner.run(events, "cumulative", tmp_path / "results")
    assert [r["step"] for r in rows] == [1, 2] and all("rollback_ok" not in r for r in rows)
    assert all(r["a_check"]["ok"] for r in rows)
    # step 2's B starts from step 1's B: its nodes include the kubelet page
    b1 = Path(rows[0]["b_dir"])
    assert any(n["doc_id"].endswith("kubelet.md") for n in read_jsonl(b1 / "nodes.jsonl"))
    assert rows[1]["b_change"]["documents_changed"] == 1  # only pods.md relative to B's step-1 state


def test_measures():
    assert precision_recall({"a", "b"}, {"b", "c", "d"}) == {
        "a": 2,
        "b": 3,
        "both": 1,
        "precision": 0.3333,
        "recall": 0.5,
    }
    assert precision_recall(set(), set())["precision"] is None
    adj = {"x": {"y"}, "y": {"x", "z"}, "z": {"y", "w"}, "w": {"z"}}
    assert within_hops(adj, {"x"}, 2) == {"x", "y", "z"}

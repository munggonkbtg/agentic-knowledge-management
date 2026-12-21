"""G3 and G4 end to end on a four-section corpus, with a fake LLM server and fake term embeddings.

No model, GPU or network is used: `httpx.Client` inside the LLM client is replaced by `FakeServer`, which answers
from the section texts it finds in the prompt, and G4's `embed_texts` is replaced by fixed vectors.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import numpy as np
import pytest

from conftest import chat_answer
from depgraph.clients import llm
from depgraph.core.config import Config
from depgraph.core.errors import StopRuleError
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.core.runrecord import wrong_stage_files
from depgraph.pipeline import g4_depends_cross
from depgraph.pipeline.g3_depends_within import run_g3
from depgraph.pipeline.g4_depends_cross import run_g4

TEXTS = {
    "d1#a": "A Pod is the smallest deployable unit of computing in Kubernetes.",
    "d1#b": "Set the restartPolicy of every Pod to OnFailure for batch work.",
    "d2#a": "A Deployment manages Pods through ReplicaSets on your behalf.",
    "d2#b": "Scale a Deployment by changing its replicas field to a new value.",
}
DEF_USE = {  # what the fake model "extracts" per section
    "d1#a": {"defines": ["Pod"], "uses": []},
    "d1#b": {"defines": ["restart policy"], "uses": ["Pod"]},
    "d2#a": {"defines": ["Deployment"], "uses": ["Pod"]},
    "d2#b": {"defines": [], "uses": ["Deployment"]},
}


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for doc, title in (("d1", "Pods"), ("d2", "Deployments")):
        rows.append({"node_id": doc, "node_type": "Document", "doc_id": doc, "heading_path": [title], "text": "..."})
    for i, (nid, text) in enumerate(TEXTS.items()):
        doc = nid.split("#")[0]
        rows.append(
            {
                "node_id": nid,
                "node_type": "Section",
                "doc_id": doc,
                "order": i,
                "heading_path": [doc, nid],
                "text": text,
            }
        )
    return rows


Judge = Callable[[str, str], str]  # (section A id, section B id) -> "yes" | "no" | "unsure" | "garbage"


class FakeServer:
    """Answers /chat/completions from the section texts found in the user message; records every request."""

    def __init__(self, judge: Judge):
        self.judge = judge
        self.chats: list[dict[str, Any]] = []

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        request = httpx.Request("POST", url)
        assert url.endswith("/v1/chat/completions"), url
        self.chats.append(json)
        user = json["messages"][1]["content"]
        found = sorted((user.index(t), nid) for nid, t in TEXTS.items() if t in user)
        if len(found) == 1:  # def-use: one section
            content = _dumps(DEF_USE[found[0][1]])
        else:  # counterfactual: A comes first in the prompt
            a, b = found[0][1], found[1][1]
            answer = self.judge(a, b)
            content = (
                "not json"
                if answer == "garbage"
                else _dumps(
                    {"depends": answer, "evidence_a": TEXTS[a][:30], "evidence_b": TEXTS[b][:30], "reason": "test"}
                )
            )
        return httpx.Response(200, json=chat_answer(content, prompt_tokens=50, completion_tokens=10), request=request)

    def close(self) -> None:
        pass


def _dumps(obj: Any) -> str:
    return json.dumps(obj)


@pytest.fixture
def run_cfg(cfg: Config) -> Config:
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    return cfg


@pytest.fixture
def llm_server(monkeypatch: pytest.MonkeyPatch) -> Callable[[Judge], FakeServer]:
    def install(judge: Judge) -> FakeServer:
        fake = FakeServer(judge)
        monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: fake)
        return fake

    return install


# ---------------------------------------------------------------- G3


def test_g3_keeps_yes_with_found_quotes_and_resumes_from_cache(run_cfg: Config, llm_server):
    fake = llm_server(lambda a, b: "yes" if (a, b) == ("d1#b", "d1#a") else "no")
    stats = run_g3(run_cfg)
    assert stats["directed_pairs_planned"] == 4 and stats["directed_pairs_checked"] == 4 and len(fake.chats) == 4
    (edge,) = read_jsonl(run_cfg.out_dir / "edges_depends_within.jsonl")
    assert (edge["source"], edge["target"], edge["edge_type"]) == ("d1#b", "d1#a", "DEPENDS")
    assert edge["attrs"]["window_distance"] == 1 and edge["cross_document"] is False
    assert len(read_jsonl(run_cfg.out_dir / "depends_within_judgements.jsonl")) == 4
    assert (run_cfg.run_dir / "stats_g3.json").exists()
    assert wrong_stage_files(run_cfg, "g3_depends_within") == []
    (run_cfg.out_dir / "edges_depends_within.jsonl").write_text("")
    assert wrong_stage_files(run_cfg, "g3_depends_within") == ["edges_depends_within.jsonl"]

    again = llm_server(lambda a, b: pytest.fail("a cached call was sent again"))  # type: ignore[arg-type, return-value]
    assert run_g3(run_cfg)["cache_hits"] == 4 and again.chats == []


def test_g3_uses_the_configured_prompt(make_config, llm_server):
    """depends.prompt picks the prompt file; edges record its name."""
    cfg = make_config(depends={"window": 2, "candidates_per_section": 3, "prompt": "depends_counterfactual"})
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    fake = llm_server(lambda a, b: "yes" if (a, b) == ("d1#b", "d1#a") else "no")
    stats = run_g3(cfg)
    assert stats["prompt"].startswith("depends_counterfactual@")
    assert all("does not itself state the detail" in c["messages"][1]["content"] for c in fake.chats)
    (edge,) = read_jsonl(cfg.out_dir / "edges_depends_within.jsonl")
    assert edge["attrs"]["prompt"] == "depends_counterfactual"


@pytest.mark.parametrize("stop_check_calls", [4, 10])
def test_g3_stop_rule_exits_3(make_config, llm_server, stop_check_calls: int):
    """With 4 pairs and stop_check_calls 10 the rule is still checked after the 4th call (was never)."""
    cfg = make_config(
        depends={"window": 2, "candidates_per_section": 3, "stop_check_calls": stop_check_calls, "stop_max_rate": 0.25}
    )
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    llm_server(lambda a, b: "garbage")  # every answer is a parse error
    with pytest.raises(StopRuleError) as e:
        run_g3(cfg)
    assert e.value.exit_code == 3
    assert str(e.value) == (  # the rule also runs over the whole step
        "STOP: parse failures or missing evidence over the limit (first calls or the whole run); see "
        + str(cfg.out_dir / "stats" / "g3_depends_within.json")
        + "; `depgraph cache-clean` lists the cached bad answers"
    )
    stats = json.loads((cfg.out_dir / "stats" / "g3_depends_within.json").read_text(encoding="utf-8"))
    assert stats["stop_rule"]["stopped"]["parse_error_rate"] == 1.0
    assert stats["stop_rule"]["checked_after"] == 4 and stats["stop_rule"]["stopped"]["after_calls"] == 4


# ---------------------------------------------------------------- G4


@pytest.fixture
def g4_inputs(run_cfg: Config, monkeypatch: pytest.MonkeyPatch) -> Config:
    """G2's section embeddings and fake term vectors (equal terms -> cosine 1, different terms -> 0)."""
    ids = sorted(TEXTS)
    np.save(run_cfg.layout.embeddings, np.eye(len(ids), dtype=np.float32))
    run_cfg.layout.embedding_ids.write_text(json.dumps({"node_ids": ids}), encoding="utf-8")

    def fake_embed(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
        vocab = sorted(set(texts))
        return np.eye(len(vocab), dtype=np.float32)[[vocab.index(t) for t in texts]], {"encode_seconds": 0.0}

    monkeypatch.setattr(g4_depends_cross, "embed_texts", fake_embed)
    return run_cfg


def test_g4_candidates_only(g4_inputs: Config, llm_server):
    fake = llm_server(lambda a, b: pytest.fail("no counterfactual call expected"))  # type: ignore[arg-type, return-value]
    stats = run_g4(g4_inputs, candidates_only=True)
    assert len(fake.chats) == 4  # def-use only
    pairs = {(c["source"], c["target"]) for c in read_jsonl(g4_inputs.out_dir / "candidates.jsonl")}
    assert pairs == {("d2#a", "d1#a")}  # user -> definer in another document only (d1#b is in the same doc)
    assert stats["candidates"]["pairs"] == 1 and stats["candidates_only"] is True


def test_g4_cross_edge_and_checkpoint_pass(g4_inputs: Config, llm_server):
    llm_server(lambda a, b: "yes")
    stats = run_g4(g4_inputs)
    (edge,) = read_jsonl(g4_inputs.out_dir / "edges_depends_cross.jsonl")
    assert (edge["source"], edge["target"], edge["cross_document"]) == ("d2#a", "d1#a", True)
    assert edge["attrs"]["matched_term"] == "Pod" and edge["attrs"]["match"] == "exact"
    assert stats["edges_per_section"] == 0.25 and stats["post_g4_checkpoint"]["passed"]
    assert wrong_stage_files(g4_inputs, "g4_depends_cross") == []


def test_g4_stop_rule_with_one_candidate(g4_inputs: Config, llm_server):
    """One candidate (< stop_check_calls 4) is still checked; a parse error there stops with exit 3."""
    llm_server(lambda a, b: "garbage")
    with pytest.raises(StopRuleError) as e:
        run_g4(g4_inputs)
    assert e.value.exit_code == 3
    stopped = json.loads((g4_inputs.run_dir / "stats_g4.json").read_text(encoding="utf-8"))["stopped"]
    assert stopped["step"] == "counterfactual" and stopped["after_calls"] == 1


def test_g4_checkpoint_fails_with_exit_4(g4_inputs: Config, llm_server):
    llm_server(lambda a, b: "no")
    with pytest.raises(StopRuleError) as e:
        run_g4(g4_inputs)
    assert e.value.exit_code == 4
    assert wrong_stage_files(g4_inputs, "g4_depends_cross") == []  # a person may still accept these edges
    assert str(e.value) == (
        "STOP: post-G4 checkpoint: fewer than 0.1 cross-document DEPENDS per section; see "
        + str(g4_inputs.out_dir / "stats" / "g4_depends_cross.json")
    )
    assert json.loads((g4_inputs.run_dir / "stats_g4.json").read_text(encoding="utf-8"))["edges"] == 0


def test_g4_leaves_out_sections_with_a_skipped_heading(make_config, llm_server, monkeypatch: pytest.MonkeyPatch):
    """d1#a defines "Pod"; skipped by its heading, it gets no def-use call and is no candidate's target."""
    cfg = make_config(depends={"window": 2, "candidates_per_section": 3, "skip_headings": [" D1#A "]})
    write_jsonl(cfg.out_dir / "nodes.jsonl", _nodes(), None, "node_id")
    ids = sorted(TEXTS)
    np.save(cfg.layout.embeddings, np.eye(len(ids), dtype=np.float32))
    cfg.layout.embedding_ids.write_text(json.dumps({"node_ids": ids}), encoding="utf-8")
    monkeypatch.setattr(g4_depends_cross, "embed_texts", lambda cfg, texts: (np.eye(len(texts)), {"encode_seconds": 0}))
    fake = llm_server(lambda a, b: pytest.fail("no candidate expected"))  # type: ignore[arg-type, return-value]
    stats = run_g4(cfg, candidates_only=True)
    assert len(fake.chats) == 3 and stats["sections_skipped_heading"] == 1
    assert "d1#a" not in {r["node_id"] for r in read_jsonl(cfg.layout.def_use)}
    assert read_jsonl(cfg.layout.candidates) == []

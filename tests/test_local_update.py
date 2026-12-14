"""Mode B of the phase-8 experiment (experiments/upload_modes/local_update.py) against mode A, the real G2-G4.

A base corpus runs through G2, G3 and G4 with a fake LLM server and fake vectors; then one upload event changes the
nodes, A runs G2-G4 again and B updates locally from the base files and A's caches. No model, GPU or network.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
import yaml

from conftest import BASE_CONFIG, _merge, chat_answer, isolate
from depgraph import g2_related, g4_depends_cross
from depgraph.core.config import Config, load_config
from depgraph.core.errors import StopRuleError
from depgraph.g2_related import run_g2
from depgraph.g3_depends_within import run_g3
from depgraph.g4_depends_cross import run_g4
from depgraph.shared import llm
from depgraph.shared.files import read_jsonl, write_jsonl
from upload_modes import local_update
from upload_modes.local_update import diff_sections, run_local_update

# section id -> (text, defines, uses); texts are never substrings of each other
SECTIONS: dict[str, tuple[str, list[str], list[str]]] = {
    "d1#a": ("A Pod is the smallest deployable unit of computing in Kubernetes.", ["Pod"], []),
    "d1#b": ("Set the restartPolicy of every Pod to OnFailure for batch work.", ["restart policy"], ["Pod"]),
    "d1#c": ("Probes let the kubelet check that a container in a Pod is healthy.", ["probe"], ["Pod", "kubelet"]),
    "d2#a": ("A Deployment manages Pods through ReplicaSets on your behalf.", ["Deployment"], ["Pod", "ReplicaSet"]),
    "d2#b": ("Scale a Deployment by changing its replicas field to a new value.", [], ["Deployment"]),
    "d2#c": ("Roll back a Deployment when a rollout does not become healthy.", ["rollback"], ["Deployment"]),
    "d3#a": ("A Service gives a stable address to a set of Pods behind it.", ["Service"], ["Pod"]),
    "d3#b": ("Headless Services return the addresses of the Pods directly.", ["headless Service"], ["Service"]),
}
TITLES = {"d1": "Pods", "d2": "Deployments", "d3": "Services", "d4": "Kubelet"}
# texts used by the events below
EXTRA: dict[str, tuple[str, list[str], list[str]]] = {
    "d4#a": ("Gardening notes: water tomatoes at dawn and mulch the beds well.", ["mulch"], []),
    "d4#b": ("Compost heaps need turning every week to stay warm inside.", ["compost"], ["mulch"]),
    "d4#k": ("The kubelet is the node agent that runs the containers of each Pod.", ["kubelet"], ["Pod"]),
    "d1#a2": ("A Pod groups one or more containers that share storage and network.", ["Pod"], []),
}
ALL = {**SECTIONS, **EXTRA}


def _text(sid: str) -> str:
    return ALL[sid][0]


def _nodes(sections: dict[str, str]) -> list[dict[str, Any]]:
    """sections: node_id -> key into ALL (so an event can give a section new text)."""
    rows: list[dict[str, Any]] = []
    for doc in sorted({n.split("#")[0] for n in sections}):
        rows.append(
            {"node_id": doc, "node_type": "Document", "doc_id": doc, "heading_path": [TITLES[doc]], "text": "."}
        )
    for i, (nid, key) in enumerate(sorted(sections.items())):
        text = _text(key)
        rows.append(
            {
                "node_id": nid,
                "node_type": "Section",
                "doc_id": nid.split("#")[0],
                "order": i,
                "heading_path": [TITLES[nid.split("#")[0]], nid],
                "text": text,
                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                "truncated_for_embedding": False,
            }
        )
    return rows


def _vector(text: str) -> np.ndarray:
    seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
    v = np.random.default_rng(seed).normal(size=32)
    return (v / np.linalg.norm(v)).astype(np.float32)


def fake_embed(cfg: Config, texts: list[str], cache_dir: Path | None = None) -> tuple[np.ndarray, dict[str, Any]]:
    vecs = np.stack([_vector(t) for t in texts]) if texts else np.zeros((0, 32), np.float32)
    return vecs, {"encode_seconds": 0.0, "texts": len(texts), "cached": 0, "embedded": len(texts)}


class FakeServer:
    """def-use from ALL; a counterfactual is `yes` when A uses a term B defines."""

    def __init__(self) -> None:
        self.chats = 0

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.chats += 1
        user = json["messages"][1]["content"]
        found = sorted((user.index(t), key) for key, (t, _, _) in ALL.items() if t in user)
        if len(found) == 1:
            _, defines, uses = ALL[found[0][1]]
            content = _dumps({"defines": defines, "uses": uses})
        else:
            a, b = found[0][1], found[1][1]
            yes = {t.lower() for t in ALL[a][2]} & {t.lower() for t in ALL[b][1]}
            content = _dumps(
                {
                    "depends": "yes" if yes else "no",
                    "evidence_a": _text(a)[:30],
                    "evidence_b": _text(b)[:30],
                    "reason": "t",
                }
            )
        return httpx.Response(200, json=chat_answer(content), request=httpx.Request("POST", url))

    def close(self) -> None:
        pass


def _dumps(obj: Any) -> str:
    return json.dumps(obj)


def _run_a(cfg: Config) -> None:
    run_g2(cfg)
    run_g3(cfg)
    try:
        run_g4(cfg)
    except StopRuleError as e:  # the post-G4 checkpoint on a tiny corpus; the files are written
        assert e.exit_code == 4


def _ids(path: Path) -> set[str]:
    return {e["edge_id"] for e in read_jsonl(path)}


OVERRIDES: dict[str, Any] = {
    "related": {"thresholds": [0.9], "top_k": [2], "load_criterion": "top_k:2"},
    "depends": {"window": 2, "candidates_per_section": 2, "stop_check_calls": 4, "stop_max_rate": 0.25},
}


def _fake_world(mp: pytest.MonkeyPatch) -> FakeServer:
    for mod in (g2_related, g4_depends_cross, local_update):
        mp.setattr(mod, "embed_texts", fake_embed)
    server = FakeServer()
    mp.setattr(llm.httpx, "Client", lambda timeout, headers: server)
    return server


@pytest.fixture(scope="module")
def base_run(tmp_path_factory: pytest.TempPathFactory) -> Config:
    """The base corpus through A, once per module; read-only for the tests (they copy its output and cache)."""
    root = tmp_path_factory.mktemp("base")
    path = root / "config" / "test.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(_merge(BASE_CONFIG, OVERRIDES), sort_keys=False), encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        isolate(mp)
        _fake_world(mp)
        cfg = load_config(path)
        write_jsonl(cfg.layout.nodes, _nodes({k: k for k in SECTIONS}), None, "node_id")
        _run_a(cfg)
    return cfg


@pytest.fixture
def world(base_run: Config, make_config: Callable[..., Config], monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A copy of the base run; returns event(sections) -> (cfg, base folder, B stats, B folder, server)."""
    cfg = make_config(**OVERRIDES)
    server = _fake_world(monkeypatch)
    for src, dst in ((base_run.out_dir, cfg.out_dir), (base_run.paths.cache, cfg.paths.cache)):
        shutil.copytree(src, dst)
    if base_run.paths.runs.exists():
        shutil.copytree(base_run.paths.runs, cfg.paths.runs)
    base_dir, base_cache = base_run.out_dir, base_run.paths.cache  # run_local_update only reads these

    def event(sections: dict[str, str]) -> tuple[Config, Any, dict[str, Any], Path, FakeServer]:
        write_jsonl(cfg.layout.nodes, _nodes(sections), None, "node_id")
        _run_a(cfg)
        before = server.chats
        out = tmp_path / "b"
        stats = run_local_update(cfg, base_dir, out, base_cache)
        assert server.chats == before, "B must read every answer from A's cache"
        return cfg, base_dir, stats, out, server

    return event


def test_new_document_with_no_shared_terms(world):
    """The new d4 shares no term with the base: DEPENDS match A, and RELATED differs only where old lists are frozen."""
    sections = {k: k for k in SECTIONS} | {"d4#a": "d4#a", "d4#b": "d4#b"}
    cfg, base_dir, stats, out, _ = world(sections)
    lay = cfg.layout
    assert stats["sections_changed"] == 2 and stats["sections_removed"] == 0 and stats["documents_changed"] == 1

    # G0/G1-like types are not B's; DEPENDS within and across documents match A exactly here
    assert _ids(out / "edges_depends_within.jsonl") == _ids(lay.edges_depends_within)
    assert _ids(out / "edges_depends_cross.jsonl") == _ids(lay.edges_depends_cross)
    assert _ids(out / "edges_depends_cross.jsonl") == _ids(base_dir / "edges_depends_cross.jsonl")

    # cost: the 2 window pairs of d4 both ways, 2 def-use calls, no counterfactual; all new to the base cache
    cost = stats["cost"]["llm"]
    assert cost["g3"] == {"requests": 2, "not_in_base_cache": 2}
    assert cost["g4_def_use"] == {"requests": 2, "not_in_base_cache": 2}
    assert cost["g4_counterfactual"] == {"requests": 0, "not_in_base_cache": 0}
    assert stats["cost"]["embedding"]["g2_sections"]["texts"] == 2

    # RELATED: B keeps the frozen lists of unchanged sections; a changed section's own top-k is the same in both
    changed = {"d4#a", "d4#b"}
    a = {e["edge_id"]: e for e in read_jsonl(lay.edges_related)}
    b = {e["edge_id"]: e for e in read_jsonl(out / "edges_related.jsonl")}
    base = _ids(base_dir / "edges_related.jsonl")
    assert set(b) - set(a), "the scenario should show a pair A's new top-k dropped and B kept"
    for eid in set(b) - set(a):  # kept from the base run although A's new top-k dropped it
        assert eid in base and not ({b[eid]["source"], b[eid]["target"]} & changed)
    for eid, e in a.items():
        for end, rank in ((e["source"], e["attrs"]["rank_source"]), (e["target"], e["attrs"]["rank_target"])):
            if end in changed and rank is not None:
                assert eid in b
                side = "rank_source" if end == e["source"] else "rank_target"
                assert b[eid]["attrs"][side] == rank


def test_old_sections_get_no_new_definer(world):
    """d4#k defines `kubelet`, which unchanged d1#c uses: A adds the candidate d1#c -> d4#k, B does not."""
    sections = {k: k for k in SECTIONS} | {"d4#k": "d4#k"}
    cfg, base_dir, stats, out, _ = world(sections)
    pair = ("d1#c", "d4#k")
    a_cands = {(c["source"], c["target"]) for c in read_jsonl(cfg.layout.candidates)}
    b_cands = {(c["source"], c["target"]) for c in read_jsonl(out / "candidates.jsonl")}
    base_cands = {(c["source"], c["target"]) for c in read_jsonl(base_dir / "candidates.jsonl")}
    assert pair in a_cands and pair not in b_cands
    assert {p for p in b_cands if p[0] != "d4#k"} == base_cands
    assert {p for p in a_cands if p[0] == "d4#k"} == {p for p in b_cands if p[0] == "d4#k"}
    a_edges = {(e["source"], e["target"]) for e in read_jsonl(cfg.layout.edges_depends_cross)}
    assert pair in a_edges and pair not in {
        (e["source"], e["target"]) for e in read_jsonl(out / "edges_depends_cross.jsonl")
    }
    assert stats["depends_cross"]["candidates_new"] == len({p for p in a_cands if p[0] == "d4#k"})


def test_update_rejudges_changed_definer_and_drops_removed(world):
    """d1#a gets new text (still defines Pod); d3#b is removed."""
    sections = {k: k for k in SECTIONS if k != "d3#b"} | {"d1#a": "d1#a2"}
    cfg, base_dir, stats, out, _ = world(sections)
    assert stats["sections_changed"] == 1 and stats["sections_removed"] == 1 and stats["documents_changed"] == 2
    b_cross = read_jsonl(out / "edges_depends_cross.jsonl")
    assert all("d3#b" not in (e["source"], e["target"]) for e in b_cross)
    assert all("d3#b" not in (e["source"], e["target"]) for e in read_jsonl(out / "edges_related.jsonl"))
    # candidates of unchanged users pointing at d1#a were judged again with its new text
    base_to_d1a = [c for c in read_jsonl(base_dir / "candidates.jsonl") if c["target"] == "d1#a"]
    assert base_to_d1a and stats["depends_cross"]["candidates_rejudged"] == sum(
        c["source"] != "d3#b" for c in base_to_d1a
    )
    new_quote = _text("d1#a2")[:30]
    for e in b_cross:
        if e["target"] == "d1#a":
            assert e["attrs"]["evidence_target"] == new_quote
    # DEPENDS within: documents d1 and d3 judged again, d2 kept; equal to A
    assert _ids(out / "edges_depends_within.jsonl") == _ids(cfg.layout.edges_depends_within)


def test_diff_sections_counts_title_change():
    base = {n["node_id"]: n for n in _nodes({k: k for k in SECTIONS})}
    now = json.loads(json.dumps(base))
    now["d2"]["heading_path"] = ["Deployment objects"]
    change = diff_sections(base, now)
    assert change.changed == {"d2#a", "d2#b", "d2#c"} and change.changed_docs == {"d2"} and not change.removed

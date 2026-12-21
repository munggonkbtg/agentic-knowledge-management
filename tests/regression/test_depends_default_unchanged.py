"""With the default config, G3 and G4 plan the same pairs, send the same requests, use the same cache keys and write
the same files as the code before the grouped DEPENDS mode was added.

The pinned hashes were computed with `_fingerprints` on `main` at 72ed970, before that change. A difference means
default runs no longer reuse cached answers or no longer give the same edges. `seconds` is left out of the judgement
records: it is the measured time of a fresh call.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import httpx
import numpy as np
import pytest

from conftest import chat_answer
from depgraph.clients import llm
from depgraph.core.config import Config
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.pipeline import g4_depends_cross
from depgraph.pipeline.common import sections_of
from depgraph.pipeline.depends import window_pairs
from depgraph.pipeline.g3_depends_within import run_g3
from depgraph.pipeline.g4_depends_cross import run_g4

# two pages; d1 has a nested section and a heading-only section, so the ancestor and min_tokens rules both apply
SECTIONS: list[tuple[str, str | None, int, str]] = [  # node_id, parent section (None = the page), n_tokens, text
    ("d1#intro", None, 30, "Alpha clusters run a control loop named the reconciler for every object."),
    ("d1#spec", None, 40, "Bravo fields in the spec set the wanted replica count for the reconciler."),
    ("d1#spec/limits", "d1#spec", 25, "Charlie limits cap the replica count at ninety for each object."),
    ("d1#status", None, 35, "Delta status reports the observed replica count after the reconciler ran."),
    ("d1#see", None, 3, "Echo see also."),
    ("d1#faq", None, 20, "Foxtrot answers: the reconciler retries a failed object every ten seconds."),
    ("d2#intro", None, 30, "Golf gateways route traffic to an object through the wanted replica count."),
    ("d2#rules", None, 30, "Hotel rules name the reconciler that owns a gateway object."),
]
DEF_USE = {  # what the fake model extracts per section
    "d1#intro": {"defines": ["reconciler"], "uses": []},
    "d1#spec": {"defines": ["replica count"], "uses": ["reconciler"]},
    "d1#spec/limits": {"defines": [], "uses": ["replica count"]},
    "d1#status": {"defines": ["observed replica count"], "uses": ["reconciler"]},
    "d1#faq": {"defines": [], "uses": ["reconciler"]},
    "d2#intro": {"defines": ["gateway"], "uses": ["replica count"]},
    "d2#rules": {"defines": [], "uses": ["reconciler", "gateway"]},
}
TEXT = {nid: text for nid, _, _, text in SECTIONS}


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [
        {"node_id": d, "node_type": "Document", "doc_id": d, "heading_path": [t], "text": "...", "n_tokens": 200}
        for d, t in (("d1", "Controllers"), ("d2", "Gateways"))
    ]
    for i, (nid, parent, n_tokens, text) in enumerate(SECTIONS):
        doc = nid.split("#")[0]
        rows.append({"node_id": nid, "node_type": "Section", "doc_id": doc, "parent_id": parent or doc, "order": i,
                     "heading_path": [doc, nid.split("#")[1]], "text": text, "n_tokens": n_tokens})  # fmt: skip
    return rows


def _yes(a: str, b: str) -> bool:
    """Every cross-page pair, and about a third of the pairs within a page."""
    return a.split("#")[0] != b.split("#")[0] or int(hashlib.sha256(f"{a}>{b}".encode()).hexdigest(), 16) % 3 == 0


class Server:
    """Answers def-use (one section in the prompt) and judge calls (A first); records every request body."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.bodies.append(json)
        user = json["messages"][1]["content"]
        found = sorted((user.index(t), nid) for nid, t in TEXT.items() if t in user)
        if len(found) == 1:
            content = _dumps(DEF_USE[found[0][1]])
        else:
            a, b = found[0][1], found[1][1]
            answer = "yes" if _yes(a, b) else "no"
            content = _dumps({"depends": answer, "reason": "r", "evidence_a": TEXT[a][:24], "evidence_b": TEXT[b][:24]})
        return httpx.Response(200, json=chat_answer(content, prompt_tokens=80, completion_tokens=12),
                              request=httpx.Request("POST", url))  # fmt: skip

    def close(self) -> None:
        pass


def _dumps(obj: Any) -> str:
    return json.dumps(obj)


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _requests(bodies: list[dict[str, Any]]) -> str:
    """The requests as a multiset: `in_order` sends from `llm.concurrency` threads, so arrival order varies."""
    return _sha(sorted(json.dumps(b, sort_keys=True, ensure_ascii=False) for b in bodies))


def _rows(path: Any) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k != "seconds"} for r in read_jsonl(path)] if path.exists() else []


def _fingerprints(cfg: Config, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    write_jsonl(cfg.layout.nodes, _nodes(), None, "node_id")
    ids = sorted(TEXT)
    np.save(cfg.layout.embeddings, np.eye(len(ids), dtype=np.float32))
    cfg.layout.embedding_ids.write_text(json.dumps({"node_ids": ids}), encoding="utf-8")

    def fake_embed(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
        vocab = sorted(set(texts))
        return np.eye(len(vocab), dtype=np.float32)[[vocab.index(t) for t in texts]], {"encode_seconds": 0.0}

    monkeypatch.setattr(g4_depends_cross, "embed_texts", fake_embed)
    server = Server()
    monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: server)
    nodes = {n["node_id"]: n for n in _nodes()}
    pairs = window_pairs(sections_of(nodes), cfg.depends.window, cfg.depends.min_tokens)

    run_g3(cfg)
    g3_bodies = list(server.bodies)
    lay = cfg.layout
    g3_rows = _rows(lay.depends_within_judgements)
    try:
        run_g4(cfg)
    except Exception as e:  # exit 4 (checkpoint) still writes the files
        assert getattr(e, "exit_code", None) == 4, e
    g4_bodies = server.bodies[len(g3_bodies) :]
    return {
        "g3_pairs": _sha(pairs),
        "g3_requests": _requests(g3_bodies),
        "g3_cache_keys": _sha([r["llm_call_id"] for r in g3_rows]),
        "g3_edges": _sha(_rows(lay.edges_depends_within)),
        "g3_judgements": _sha(g3_rows),
        "g3_unsure": _sha(_rows(lay.depends_within_unsure)),
        "g4_requests": _requests(g4_bodies),
        "g4_def_use": _sha(_rows(lay.def_use)),
        "g4_candidates": _sha(_rows(lay.candidates)),
        "g4_edges": _sha(_rows(lay.edges_depends_cross)),
        "g4_judgements": _sha(_rows(lay.depends_cross_judgements)),
        "counts": f"{len(pairs)} pairs, {len(g3_bodies)} g3 calls, {len(g4_bodies)} g4 calls",
    }


CONFIG = {"depends": {"window": 3, "candidates_per_section": 2, "min_tokens": 10, "stop_check_calls": 2,
                      "stop_max_rate": 0.5}}  # fmt: skip

PINNED = {  # computed on main at 72ed970 (the two request hashes: as multisets, also at 72ed970)
    "g3_pairs": "f17c4a3eccb223c8",
    "g3_requests": "d658a3e7a37dd3b6",
    "g3_cache_keys": "9550e2e3fbedbf3a",
    "g3_edges": "888c9f718f0c675c",
    "g3_judgements": "39caa3470c1a4439",
    "g3_unsure": "4f53cda18c2baa0c",
    "g4_requests": "b615be138e03c0dc",
    "g4_def_use": "353f10cfad6ab0a1",
    "g4_candidates": "3d479ce51054d9a0",
    "g4_edges": "5de087971ebbb9cc",
    "g4_judgements": "ce33b1086e6867d9",
    "counts": "16 pairs, 16 g3 calls, 9 g4 calls",
}


def test_default_config_plans_sends_and_writes_what_main_did(make_config, monkeypatch):  # type: ignore[no-untyped-def]
    assert _fingerprints(make_config(**CONFIG), monkeypatch) == PINNED

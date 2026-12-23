"""Shared fixtures: a self-contained config in tmp_path and a scripted stand-in for httpx (no LLM server needed)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from depgraph.core.config import (
    EMBEDDING_ENV_KEYS,
    EMBEDDING_KEY_VAR,
    LLM_ENV_KEYS,
    LLM_KEY_VAR,
    Config,
    load_config,
)
from depgraph.core.files import sha256_by_name, write_json

REPO = Path(__file__).resolve().parent.parent

BASE_CONFIG: dict[str, Any] = {
    "run_id": "test-run",
    "seed": 13,
    "llm": {
        "base_url": "http://llm.invalid:8000/v1",
        "model": "test-model:q4",
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "max_tokens": 256,
    },
    "embedding": {"model": "Qwen/Qwen3-Embedding-8B", "device": "cpu"},
    "dataset": {"root": "dataset"},
    "scope": {"include": ["concepts/**"]},
    "related": {"thresholds": [0.9], "top_k": [5], "load_criterion": "top_k:5"},
    "depends": {"window": 2, "candidates_per_section": 3, "stop_check_calls": 4, "stop_max_rate": 0.25},
    "neo4j": {"batch_size": 500},
    "paths": {
        "output": "output",
        "cache": "cache",
        "runs": "runs",
        "prompts": str(REPO / "prompts"),
    },
}


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def isolate(mp: pytest.MonkeyPatch, git: bool = False, tokenizer: bool = False) -> None:
    """The guards every test runs under; module-scoped fixtures call this themselves (autouse does not reach them).

    A shell LLM_BASE_URL etc. must not leak in (tmp repos have no .env unless a test writes one), record_stage's
    6 git subprocesses per stage (~0.35 s on Windows) are stubbed unless `git`, and the embedding tokenizer (~30 s to
    load, a download on first use) is the word-count stand-in unless `tokenizer`."""
    for name in [*LLM_ENV_KEYS, *EMBEDDING_ENV_KEYS, LLM_KEY_VAR, EMBEDDING_KEY_VAR]:
        mp.delenv(name, raising=False)
    if not git:
        mp.setattr("depgraph.core.runrecord.git_info", lambda repo: {"commit": None, "tag": None, "dirty": None})
    if not tokenizer:
        fake_tokenizer(mp)


def leave_record(cfg: Config, stage: str) -> None:
    """What a faked G2, G3 or G4 must leave like the real one: stats that record its files."""
    lay = cfg.layout
    name, outputs = {
        "g2": ("g2_related", [lay.edges_related]),
        "g3": ("g3_depends_within", [lay.edges_depends_within]),
        "g4": ("g4_depends_cross", [lay.edges_depends_cross]),
    }[stage]
    old = json.loads(lay.stats(name).read_text(encoding="utf-8")) if lay.stats(name).exists() else {}
    record = {"inputs_sha256": sha256_by_name(lay.root, [lay.nodes]),
              "outputs_sha256": sha256_by_name(lay.root, outputs)}  # fmt: skip
    write_json(lay.stats(name), {**old, **record})


@pytest.fixture(autouse=True)
def _isolated(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = request.node.get_closest_marker
    isolate(monkeypatch, git=marker("real_git") is not None, tokenizer=marker("real_tokenizer") is not None)


@pytest.fixture
def make_config(tmp_path: Path) -> Callable[..., Config]:
    """make_config(**overrides) -> Config loaded from tmp_path/config/test.yaml (paths relative to tmp_path)."""

    def make(**overrides: Any) -> Config:
        raw = _merge(BASE_CONFIG, overrides)
        path = tmp_path / "config" / "test.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        return load_config(path)

    return make


@pytest.fixture
def cfg(make_config: Callable[..., Config]) -> Config:
    return make_config()


class ScriptedHTTP:
    """Stands in for httpx.Client: each post() returns (or raises) the next scripted item.

    An item is an Exception (raised), an int status code (error response), or a dict (200 with that JSON body)."""

    def __init__(self, *script: Any):
        self.script = list(script)
        self.posts: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.posts.append((url, json))
        item = self.script.pop(0) if self.script else self.script_default()
        request = httpx.Request("POST", url)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, int):
            return httpx.Response(item, text=f"error {item}", request=request)
        if isinstance(item, str):
            return httpx.Response(200, text=item, request=request)
        return httpx.Response(200, content=_json_bytes(item), request=request)

    def script_default(self) -> Any:
        raise AssertionError("unexpected extra HTTP call")

    def close(self) -> None:
        pass


def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj).encode("utf-8")


def chat_answer(
    content: str, reasoning: str | None = None, prompt_tokens: int = 120, completion_tokens: int = 30
) -> dict[str, Any]:
    """An OpenAI-compatible /v1/chat/completions response body (vLLM / llama.cpp style reasoning field)."""
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content, "reasoning_content": reasoning},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def fake_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand-in for the embedding tokenizer (no download): a token is a word, and its offsets the word's span."""
    monkeypatch.setattr(
        "depgraph.clients.embedding.embedding_token_count", lambda emb, text, raw=False: len(text.split())
    )
    monkeypatch.setattr(
        "depgraph.clients.embedding.embedding_token_offsets",
        lambda emb, text: [(m.start(), m.end()) for m in re.finditer(r"\S+", text)],
    )

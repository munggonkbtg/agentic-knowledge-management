"""Shared fixtures: a self-contained config in tmp_path and a scripted stand-in for httpx (no Ollama needed)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from depgraph.config import LLM_ENV_KEYS, LLM_KEY_VAR, Config, load_config

REPO = Path(__file__).resolve().parent.parent

BASE_CONFIG: dict[str, Any] = {
    "run_id": "test-run",
    "seed": 13,
    "llm": {
        "base_url": "http://ollama.invalid:11434",
        "model": "test-model:q4",
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "num_ctx": 4096,
        "max_tokens": 256,
    },
    "embedding": {"model": "intfloat/multilingual-e5-large", "device": "cpu"},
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
        "model_check": "model_check",
    },
}


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@pytest.fixture(autouse=True)
def _no_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A shell LLM_BASE_URL etc. must not leak into tests (tmp repos have no .env unless a test writes one)."""
    for name in [*LLM_ENV_KEYS, LLM_KEY_VAR]:
        monkeypatch.delenv(name, raising=False)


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


def chat_answer(content: str, thinking: str | None = None) -> dict[str, Any]:
    """An Ollama /api/chat response body."""
    return {
        "message": {"role": "assistant", "content": content, "thinking": thinking},
        "prompt_eval_count": 120,
        "eval_count": 30,
        "done_reason": "stop",
    }


def openai_answer(content: str, reasoning: str | None = None) -> dict[str, Any]:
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
        "usage": {"prompt_tokens": 90, "completion_tokens": 12, "total_tokens": 102},
    }

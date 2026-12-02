"""LLM calls through the native Ollama API, cached in SQLite.

Why the native API (decision 2026-12-01, docs/decisions.md): Ollama's OpenAI-compatible /v1 ignores
per-request num_ctx and has no top_k, so config values would silently not apply.

Cache key = sha256(prompt version, model tag, revision, sampling, thinking, filled prompt). A cached call is
never sent again, so a stopped run resumes without repeating LLM work. HTTP errors are not cached; an answer
that is not valid JSON IS cached (parsed_json NULL), so a re-run reproduces the same parse_error instead of
asking again.

Retries: transport errors (connection refused, timeouts) and HTTP 5xx are retried MAX_ATTEMPTS times with a
growing pause (the first call may fail while Ollama loads the model); HTTP 4xx is a request error and fails at once.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import httpx

from depgraph.config import Config
from depgraph.core.hashing import sha256_text
from depgraph.infra.runinfo import now_utc

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
MAX_ATTEMPTS = 3
RETRY_BACKOFF_S = 5  # pause after attempt k is k * RETRY_BACKOFF_S seconds
ERROR_TEXT_CHARS = 300  # how much of an error response body goes into the exception message


class LLMError(RuntimeError):
    """An LLM call that failed for good (after retries, on HTTP 4xx, or with an unusable response)."""


# ---------------------------------------------------------------- prompts


@dataclass(frozen=True)
class Prompt:
    name: str  # e.g. depends_counterfactual_v1
    version: str  # name + short hash of the file, so an edited file never reuses old cache entries
    system: str
    user: Template


def load_prompt(prompts_dir: Path, name: str) -> Prompt:
    path = prompts_dir / f"{name}.md"
    raw = path.read_text(encoding="utf-8")
    parts = re.split(r"^## (system|user)\s*$", raw, flags=re.MULTILINE)
    sections = {parts[i]: parts[i + 1].strip("\n") for i in range(1, len(parts) - 1, 2)}
    return Prompt(
        name=name,
        version=f"{name}@{sha256_text(raw)[:12]}",
        system=sections["system"].strip(),
        user=Template(sections["user"].strip() + "\n"),
    )


# ---------------------------------------------------------------- parsing


def strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks (also an unclosed leading one)."""
    text = THINK_RE.sub("", text)
    if "<think>" in text.lower():
        text = text[: text.lower().index("<think>")]
    return text.strip()


def parse_json_object(text: str) -> dict[str, Any] | None:
    """First balanced {...} in the answer after removing thinking and code fences; None if not JSON."""
    s = strip_thinking(text)
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s.strip())
    start = s.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start : i + 1])
                        return obj if isinstance(obj, dict) else None
                    except json.JSONDecodeError:
                        break
        start = s.find("{", start + 1)
    return None


# ---------------------------------------------------------------- cache

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    key TEXT PRIMARY KEY,
    prompt_version TEXT NOT NULL,
    model TEXT NOT NULL,
    request_json TEXT NOT NULL,
    raw TEXT NOT NULL,
    thinking TEXT,
    parsed_json TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    seconds REAL,
    done_reason TEXT,
    called_at TEXT NOT NULL
)
"""


@dataclass
class CallResult:
    key: str
    parsed: dict[str, Any] | None
    raw: str
    thinking: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    seconds: float | None
    done_reason: str | None
    cache_hit: bool


class LLMClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        llm = cfg.llm
        if llm.api != "ollama":
            raise SystemExit(f"llm.api={llm.api!r} not implemented (only 'ollama')")
        cfg.paths.cache.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cfg.paths.cache / "llm.sqlite")
        self.db.execute(SCHEMA)
        self.db.commit()
        self.http = httpx.Client(timeout=llm.timeout_s)

    def close(self) -> None:
        self.db.close()
        self.http.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def unload(self) -> None:
        """Ask Ollama to free the model now (keep_alive 0) so e5 can use the GPU without both loaded."""
        url = self.cfg.llm.base_url.rstrip("/") + "/api/generate"
        # best effort: Ollama frees the model after its own keep-alive timeout anyway
        with contextlib.suppress(httpx.HTTPError):
            self.http.post(url, json={"model": self.cfg.llm.model, "keep_alive": 0})

    # the part of the request that defines the answer; everything here is in the cache key
    def _request(self, prompt: Prompt, user_text: str, repeat: int = 0) -> dict[str, Any]:
        llm = self.cfg.llm
        think: bool | str = False
        if llm.thinking:
            think = llm.reasoning_effort or True
        req: dict[str, Any] = {
            "model": llm.model,
            "revision": llm.revision,
            "prompt_version": prompt.version,
            "think": think,
            "options": {
                "temperature": llm.temperature,
                "top_p": llm.top_p,
                "top_k": llm.top_k,
                "num_ctx": llm.num_ctx,
                "num_predict": llm.max_tokens,
                "seed": self.cfg.seed + repeat,
            },
            "messages": [{"role": "system", "content": prompt.system}, {"role": "user", "content": user_text}],
        }
        if repeat:
            req["repeat"] = repeat  # only repeats add the key, so repeat 0 shares the cache with the pipeline
        return req

    def _post_chat(self, body: dict[str, Any]) -> tuple[dict[str, Any], float]:
        """POST /api/chat with retries; returns (response JSON, seconds of the successful attempt)."""
        url = self.cfg.llm.base_url.rstrip("/") + "/api/chat"
        last: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            t0 = time.perf_counter()
            try:
                r = self.http.post(url, json=body)
            except httpx.TransportError as e:
                last = e
            else:
                if r.status_code < 400:
                    try:
                        data = r.json()
                    except ValueError as e:
                        raise LLMError(f"Ollama returned a body that is not JSON: {r.text[:ERROR_TEXT_CHARS]}") from e
                    if not isinstance(data, dict):
                        raise LLMError(f"Ollama returned {type(data).__name__}, expected a JSON object")
                    return data, time.perf_counter() - t0
                err = f"HTTP {r.status_code}: {r.text[:ERROR_TEXT_CHARS]}"
                if r.status_code < 500:
                    raise LLMError(err)  # bad request / unknown model: retrying cannot help
                last = LLMError(err)
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_S * attempt)
        raise LLMError(f"LLM call failed after {MAX_ATTEMPTS} attempts: {last}") from last

    def call(self, prompt: Prompt, repeat: int = 0, **fields: str) -> CallResult:
        user_text = prompt.user.substitute(**fields)
        req = self._request(prompt, user_text, repeat)
        key = sha256_text(json.dumps(req, sort_keys=True, ensure_ascii=False))
        row = self.db.execute(
            "SELECT raw, thinking, parsed_json, prompt_tokens, completion_tokens, seconds, "
            "done_reason FROM calls WHERE key = ?",
            (key,),
        ).fetchone()
        if row:
            return CallResult(
                key,
                json.loads(row[2]) if row[2] else None,
                row[0],
                row[1],
                row[3],
                row[4],
                row[5],
                row[6],
                cache_hit=True,
            )

        body = {
            "model": req["model"],
            "messages": req["messages"],
            "think": req["think"],
            "options": req["options"],
            "stream": False,
        }
        data, seconds = self._post_chat(body)
        msg = data.get("message")
        if not isinstance(msg, dict):
            raise LLMError(f"Ollama response has no 'message' object (keys: {sorted(data)})")
        raw = msg.get("content") or ""
        thinking = msg.get("thinking") or None
        parsed = parse_json_object(raw)
        res = CallResult(
            key,
            parsed,
            raw,
            thinking,
            data.get("prompt_eval_count"),
            data.get("eval_count"),
            round(seconds, 3),
            data.get("done_reason"),
            cache_hit=False,
        )
        self.db.execute(
            "INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                prompt.version,
                req["model"],
                json.dumps(req, ensure_ascii=False),
                raw,
                thinking,
                json.dumps(parsed, ensure_ascii=False) if parsed is not None else None,
                res.prompt_tokens,
                res.completion_tokens,
                res.seconds,
                res.done_reason,
                now_utc(),
            ),
        )
        self.db.commit()
        return res

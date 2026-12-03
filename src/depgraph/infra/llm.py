"""LLM calls, cached in SQLite. Two wire formats behind one `call()`, picked by `llm.api`:

- "ollama": Ollama's native /api/chat. Why not Ollama's /v1 (decision 19): it ignores per-request num_ctx and has
  no top_k, so config values would silently not apply.
- "openai": any OpenAI-compatible server (vLLM, llama.cpp server, LM Studio) at `<base_url>/chat/completions`, with
  base_url ending in /v1 (decision 57). num_ctx cannot be sent there: the server's own context length applies.

Every caller (pipeline, model check, environment check) builds URLs, bodies and answers through this module, so the
endpoint is configured in one place (`cfg.llm`, which LLM_BASE_URL etc. in .env may override).

Cache key = sha256(prompt version, model tag, revision, sampling, thinking, filled prompt; plus the api when it is not
ollama). The base_url is not in it, so moving a server keeps the cache. A cached call is never sent again, so a
stopped run resumes without repeating LLM work. HTTP errors are not cached; an answer that is not valid JSON IS cached
(parsed_json NULL), so a re-run reproduces the same parse_error instead of asking again.

Retries: transport errors (connection refused, timeouts) and HTTP 5xx are retried `llm.max_attempts` times with a
growing pause (the first call may fail while the server loads the model); HTTP 4xx is a request error and fails at
once. Connecting has its own short timeout (`llm.connect_timeout_s`) so a VPN that is down fails fast.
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

from depgraph.config import Config, LLMConfig, llm_api_key
from depgraph.core.hashing import sha256_text
from depgraph.infra.runinfo import now_utc

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
ERROR_TEXT_CHARS = 300  # how much of an error response body goes into the exception message


class LLMError(RuntimeError):
    """An LLM call that failed for good (after retries, on HTTP 4xx, or with an unusable response)."""


# ---------------------------------------------------------------- endpoints and wire formats


def chat_url(llm: LLMConfig) -> str:
    return llm.base_url + ("/chat/completions" if llm.api == "openai" else "/api/chat")


def models_url(llm: LLMConfig) -> str:
    return llm.base_url + ("/models" if llm.api == "openai" else "/api/tags")


def http_timeout(llm: LLMConfig) -> httpx.Timeout:
    return httpx.Timeout(llm.timeout_s, connect=llm.connect_timeout_s)


def auth_headers(cfg: Config) -> dict[str, str]:
    """The API-key header for every LLM request, or {} when LLM_API_KEY is not set (decision 58)."""
    key = llm_api_key(cfg.config_file)
    if not key:
        return {}
    header = cfg.llm.api_key_header
    return {header: f"Bearer {key}" if header.lower() == "authorization" else key}


def auth_summary(cfg: Config) -> str:
    """How requests are authenticated, without the key: for check-llm output."""
    return f"LLM_API_KEY in header {cfg.llm.api_key_header}" if llm_api_key(cfg.config_file) else "none"


def served_models(llm: LLMConfig, data: Any) -> list[str]:
    """Model names in a models_url() response."""
    if llm.api == "openai":
        return sorted(str(m.get("id")) for m in data.get("data", []) if isinstance(m, dict))
    return sorted(str(m.get("name")) for m in data.get("models", []) if isinstance(m, dict))


def chat_body(llm: LLMConfig, messages: list[dict[str, str]], think: bool | str, options: dict[str, Any]) -> dict:
    """The HTTP body for one non-streaming chat call. `options` uses Ollama's names (num_predict, num_ctx, ...)."""
    if llm.api == "ollama":
        return {"model": llm.model, "messages": messages, "think": think, "options": options, "stream": False}
    body: dict[str, Any] = {"model": llm.model, "messages": messages, "stream": False}
    for ours, theirs in (("temperature", "temperature"), ("top_p", "top_p"), ("top_k", "top_k"), ("seed", "seed")):
        if ours in options:
            body[theirs] = options[ours]
    if "num_predict" in options:
        body["max_tokens"] = options["num_predict"]
    # Qwen's thinking switch through the chat template (vLLM, llama.cpp server); other servers ignore it
    body["chat_template_kwargs"] = {"enable_thinking": bool(think)}
    if isinstance(think, str):
        body["reasoning_effort"] = think
    return body


@dataclass
class Answer:
    content: str
    thinking: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    done_reason: str | None


def parse_answer(llm: LLMConfig, data: dict[str, Any]) -> Answer:
    """Pull the answer out of a chat response; LLMError if the response has no usable message."""
    if llm.api == "ollama":
        msg = data.get("message")
        if not isinstance(msg, dict):
            raise LLMError(f"Ollama response has no 'message' object (keys: {sorted(data)})")
        return Answer(
            msg.get("content") or "",
            msg.get("thinking") or None,
            data.get("prompt_eval_count"),
            data.get("eval_count"),
            data.get("done_reason"),
        )
    choices = data.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    msg = choice.get("message") if isinstance(choice, dict) else None
    if not isinstance(choice, dict) or not isinstance(msg, dict):
        raise LLMError(f"OpenAI-compatible response has no choices[0].message (keys: {sorted(data)})")
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return Answer(
        msg.get("content") or "",
        msg.get("reasoning_content") or msg.get("reasoning") or None,
        usage.get("prompt_tokens"),
        usage.get("completion_tokens"),
        choice.get("finish_reason"),
    )


def unreachable_message(llm: LLMConfig, config_file: Path | None, attempts: int, err: Exception) -> str:
    """The error shown when the LLM server cannot be reached or does not answer in time."""
    where = f"LLM_BASE_URL in .env (or llm.base_url in {config_file.name if config_file else 'the config'})"
    tries = f"{attempts} attempt" + ("s" if attempts != 1 else "")
    if isinstance(err, httpx.TimeoutException) and not isinstance(err, httpx.ConnectTimeout):
        return (
            f"no answer from the LLM at {llm.base_url} within timeout_s={llm.timeout_s:g}s "
            f"({tries}, {type(err).__name__}). The server is reachable but slow or overloaded; "
            "raise llm.timeout_s or check the server."
        )
    return (
        f"cannot reach the LLM at {llm.base_url} after {tries} ({type(err).__name__}: {err}). "
        f"Is the VPN connected and the LLM server running? The endpoint comes from {where}; "
        "test it with `depgraph check-llm`."
    )


def post_chat(
    http: httpx.Client, llm: LLMConfig, body: dict[str, Any], config_file: Path | None = None
) -> tuple[dict[str, Any], float]:
    """POST a chat body with retries; returns (response JSON, seconds of the successful attempt)."""
    url = chat_url(llm)
    last: Exception | None = None
    for attempt in range(1, llm.max_attempts + 1):
        t0 = time.perf_counter()
        try:
            r = http.post(url, json=body)
        except httpx.TransportError as e:
            last = e
        else:
            if r.status_code < 400:
                try:
                    data = r.json()
                except ValueError as e:
                    raise LLMError(f"LLM server returned a body that is not JSON: {r.text[:ERROR_TEXT_CHARS]}") from e
                if not isinstance(data, dict):
                    raise LLMError(f"LLM server returned {type(data).__name__}, expected a JSON object")
                return data, time.perf_counter() - t0
            err = f"HTTP {r.status_code} from {url}: {r.text[:ERROR_TEXT_CHARS]}"
            if r.status_code < 500:
                # bad request / unknown model: retrying cannot help
                raise LLMError(
                    f"{err} (model {llm.model!r}; check LLM_MODEL / llm.model against the server's models with "
                    "`depgraph check-llm`)"
                )
            last = LLMError(err)
        if attempt < llm.max_attempts:
            time.sleep(llm.retry_backoff_s * attempt)
    if isinstance(last, httpx.TransportError):
        raise LLMError(unreachable_message(llm, config_file, llm.max_attempts, last)) from last
    raise LLMError(f"LLM call failed after {llm.max_attempts} attempts: {last}") from last


def model_digest(llm: LLMConfig) -> str | None:
    """Ollama's digest of the configured model (None for other servers or when it cannot be read)."""
    if llm.api != "ollama":
        return None
    try:
        r = httpx.get(models_url(llm), timeout=httpx.Timeout(10, connect=llm.connect_timeout_s))
        for m in r.json().get("models", []):
            if m.get("name") == llm.model:
                return m.get("digest")
    except Exception:  # noqa: BLE001 - best effort, recorded as null
        return None
    return None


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
        cfg.paths.cache.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cfg.paths.cache / "llm.sqlite")
        self.db.execute(SCHEMA)
        self.db.commit()
        self.http = httpx.Client(timeout=http_timeout(cfg.llm), headers=auth_headers(cfg))

    def close(self) -> None:
        self.db.close()
        self.http.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def unload(self) -> None:
        """Ask Ollama to free the model now (keep_alive 0) so e5 can use the GPU without both loaded.

        No-op for an OpenAI-compatible server: it has no unload call, and it usually runs on another machine."""
        if self.cfg.llm.api != "ollama":
            return
        url = self.cfg.llm.base_url + "/api/generate"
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
        if llm.api != "ollama":
            req["api"] = llm.api  # only non-Ollama servers add the key, so existing Ollama caches stay valid
        return req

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

        llm = self.cfg.llm
        body = chat_body(llm, req["messages"], req["think"], req["options"])
        data, seconds = post_chat(self.http, llm, body, self.cfg.config_file)
        ans = parse_answer(llm, data)
        raw = ans.content
        parsed = parse_json_object(raw)
        res = CallResult(
            key,
            parsed,
            raw,
            ans.thinking,
            ans.prompt_tokens,
            ans.completion_tokens,
            round(seconds, 3),
            ans.done_reason,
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
                ans.thinking,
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

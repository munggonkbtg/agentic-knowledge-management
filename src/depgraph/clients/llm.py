"""LLM calls, cached in SQLite, to an OpenAI-compatible server (vLLM, llama.cpp server, LM Studio) at
`<base_url>/chat/completions`, with base_url ending in /v1 (Ollama's native API was removed). The context
length is the server's own setting: it cannot be sent per request.

Every caller (pipeline, environment check) builds URLs, bodies and answers through this module, so the
endpoint is configured in one place (`cfg.llm`, which LLM_BASE_URL etc. in .env may override).

Cache key = sha256(prompt version, model, revision, sampling, thinking, filled prompt, api="openai"). The base_url is
not in it, so moving a server keeps the cache. A cached call is never sent again, so a
stopped run resumes without repeating LLM work. HTTP errors are not cached; an answer that is not valid JSON IS cached
(parsed_json NULL), so a re-run reproduces the same parse_error instead of asking again.

Retries: transport errors (connection refused, timeouts), HTTP 429 and 5xx are retried `llm.max_attempts` times with
a growing pause (the first call may fail while the server loads the model), or after the 429's `Retry-After` seconds;
other HTTP 4xx is a request error and fails at once. `llm.max_requests_per_minute` paces the start of every request,
retries included; cache hits are never paced. Connecting has its own short timeout (`llm.connect_timeout_s`) so a VPN
that is down fails fast.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any, TypeVar
from urllib.parse import urlsplit, urlunsplit

import httpx

from depgraph.core.config import Config, LLMConfig, llm_api_key
from depgraph.core.errors import LLMError  # noqa: F401 - raised here, re-exported for callers
from depgraph.core.files import now_utc, sha256_text

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
ERROR_TEXT_CHARS = 300  # how much of an error response body goes into the exception message


# ---------------------------------------------------------------- endpoints and wire formats


def chat_url(llm: LLMConfig) -> str:
    return llm.base_url + "/chat/completions"


def models_url(llm: LLMConfig) -> str:
    return llm.base_url + "/models"


def http_timeout(llm: LLMConfig) -> httpx.Timeout:
    return httpx.Timeout(llm.timeout_s, connect=llm.connect_timeout_s)


def auth_headers(cfg: Config) -> dict[str, str]:
    """The API-key header for every LLM request, or {} when LLM_API_KEY is not set."""
    key = llm_api_key(cfg.config_file)
    if not key:
        return {}
    header = cfg.llm.api_key_header
    return {header: f"Bearer {key}" if header.lower() == "authorization" else key}


def auth_summary(cfg: Config) -> str:
    """How requests are authenticated, without the key: for check-llm output."""
    return f"LLM_API_KEY in header {cfg.llm.api_key_header}" if llm_api_key(cfg.config_file) else "none"


def served_models(data: Any) -> list[str]:
    """Model names in a models_url() response."""
    return sorted(str(m.get("id")) for m in data.get("data", []) if isinstance(m, dict))


SAMPLING_KEYS = ("temperature", "top_p", "top_k", "seed", "max_tokens")


def think_switch(llm: LLMConfig) -> bool | str:
    """`llm.reasoning_effort` when set, else `llm.thinking`. Effort "none" with thinking off is the only switch some
    /v1 servers obey; it is sent and is in the cache key, a null effort leaves both as before."""
    return llm.reasoning_effort or llm.thinking


def chat_body(llm: LLMConfig, messages: list[dict[str, str]], think: bool | str, options: dict[str, Any]) -> dict:
    """The HTTP body for one non-streaming chat call. `options` holds the SAMPLING_KEYS that apply.

    top_k and seed are not in the OpenAI spec; vLLM and llama.cpp server honour them, others may ignore them."""
    body: dict[str, Any] = {"model": llm.model, "messages": messages, "stream": False}
    body.update({k: options[k] for k in SAMPLING_KEYS if k in options})
    # Qwen's thinking switch through the chat template (vLLM, llama.cpp server); other servers ignore it
    body["chat_template_kwargs"] = {"enable_thinking": think not in (False, "none")}
    if isinstance(think, str):
        body["reasoning_effort"] = think
    for k in llm.omit_params:  # servers that reject fields outside the OpenAI spec
        body.pop(k, None)
    body.update(llm.extra_body)
    return body


@dataclass
class Answer:
    content: str
    thinking: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    done_reason: str | None


def parse_answer(data: dict[str, Any]) -> Answer:
    """Pull the answer out of a chat response; LLMError if the response has no usable message."""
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


class RateLimiter:
    """At most `per_minute` request starts in any 60 s window, shared by every thread of one client.

    A thread that would exceed the limit sleeps (holding the lock, so waiting threads start in turn) until the
    oldest start in the window is 60 s old. `clock` and `sleep` are injectable so tests need no real waiting."""

    WINDOW_S = 60.0

    def __init__(
        self,
        per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.per_minute = per_minute
        self._clock, self._sleep = clock, sleep
        self._starts: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            while True:
                now = self._clock()
                while self._starts and now - self._starts[0] >= self.WINDOW_S:
                    self._starts.popleft()
                if len(self._starts) < self.per_minute:
                    self._starts.append(now)
                    return
                self._sleep(self.WINDOW_S - (now - self._starts[0]))


def retry_after_s(r: httpx.Response) -> float | None:
    """A `Retry-After` header given in seconds; None when absent or an HTTP date (then the backoff applies)."""
    try:
        value = float(r.headers.get("retry-after", ""))
    except ValueError:
        return None
    return value if value >= 0 else None


def post_chat(
    http: httpx.Client,
    llm: LLMConfig,
    body: dict[str, Any],
    config_file: Path | None = None,
    limiter: RateLimiter | None = None,
) -> tuple[dict[str, Any], float]:
    """POST a chat body with retries; returns (response JSON, seconds of the successful attempt).

    With a `limiter`, every attempt (retries included) waits for its turn first; the wait is not in the seconds."""
    url = chat_url(llm)
    last: Exception | None = None
    for attempt in range(1, llm.max_attempts + 1):
        wait = llm.retry_backoff_s * attempt
        if limiter is not None:
            limiter.acquire()
        t0 = time.perf_counter()
        try:
            r = http.post(url, json=body)
        except httpx.TransportError as e:
            if isinstance(e, httpx.ReadTimeout):
                # the server got the request and may still be generating: a retry would queue a second copy
                raise LLMError(unreachable_message(llm, config_file, attempt, e)) from e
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
            if r.status_code < 500 and r.status_code != 429:  # 429: rate limited, worth another try
                # bad request / unknown model: retrying cannot help
                raise LLMError(
                    f"{err} (model {llm.model!r}; check LLM_MODEL / llm.model against the server's models with "
                    "`depgraph check-llm`)"
                )
            last = LLMError(err)
            if r.status_code == 429 and (after := retry_after_s(r)) is not None:
                wait = after  # the server says when to come back
        if attempt < llm.max_attempts:
            time.sleep(wait)
    if isinstance(last, httpx.TransportError):
        raise LLMError(unreachable_message(llm, config_file, llm.max_attempts, last)) from last
    raise LLMError(f"LLM call failed after {llm.max_attempts} attempts: {last}") from last


# ---------------------------------------------------------------- prompts


@dataclass(frozen=True)
class Prompt:
    name: str  # e.g. depends_counterfactual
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
    """First balanced {...} in the answer after removing thinking and code fences; None if not JSON. An answer
    that only parses with its `<think>` kept (the tag is quoted inside a JSON string) is read that way."""
    got = _first_object(strip_thinking(text))
    if got is not None:
        return got
    t = text.strip()
    while m := THINK_RE.match(t):  # leading thinking only
        t = t[m.end() :].lstrip()
    quoted = 0 <= t.find("{") < t.lower().find("<think>")  # the object opens before the tag
    return _first_object(t) if quoted else None


def _first_object(s: str) -> dict[str, Any] | None:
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


def bad_rows(
    cache_file: Path, prompt_version: str | None = None, model: str | None = None, wrong_shape: Sequence[str] = ()
) -> list[tuple[str, ...]]:
    """(key, prompt_version, model, why) of cached answers that never parsed or were cut at max_tokens (QA-015),
    and of the keys in `wrong_shape`: answers a stage read as JSON of the wrong shape, which only it can tell.
    They stay cached on purpose (the key layout is pinned); `depgraph cache-clean` removes them."""
    if not cache_file.is_file():
        return []
    db = sqlite3.connect(cache_file)
    try:
        sql = (
            "SELECT key, prompt_version, model, CASE WHEN parsed_json IS NULL THEN 'not_parsed' "
            "WHEN done_reason = 'length' THEN 'length' ELSE 'wrong_shape' END "
            "FROM calls "
            "WHERE (parsed_json IS NULL OR done_reason = 'length' OR key IN (SELECT value FROM json_each(?)))"
            " AND (? IS NULL OR prompt_version = ?) AND (? IS NULL OR model = ?) ORDER BY key"
        )
        args = (json.dumps(list(wrong_shape)), prompt_version, prompt_version, model, model)
        return [tuple(r) for r in db.execute(sql, args)]
    finally:
        db.close()


def server_of(base_url: str) -> str:
    """The server as recorded in the cache: scheme, host, port and path; never a user, password or query."""
    u = urlsplit(base_url)
    host = u.hostname or ""
    return urlunsplit((u.scheme, f"{host}:{u.port}" if u.port else host, u.path, "", ""))


def delete_rows(cache_file: Path, keys: list[str]) -> None:
    db = sqlite3.connect(cache_file)
    try:
        db.executemany("DELETE FROM calls WHERE key = ?", [(k,) for k in keys])
        db.commit()
    finally:
        db.close()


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


log = logging.getLogger("depgraph")

T = TypeVar("T")
R = TypeVar("R")


def in_order(ask: Callable[[T], R], items: Sequence[T], alone: int, workers: int) -> Iterator[R]:
    """ask(item) for every item, results in the order of `items`. The first `alone` one at a time (the stop rule may
    end the step after them), the rest `workers` at once. The first error ends it; calls not started are dropped."""
    yield from map(ask, items[:alone])
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        yield from pool.map(ask, items[alone:])
    finally:
        pool.shutdown(cancel_futures=True)


class LLMClient:
    """Threads may share one client: httpx.Client allows it, and `_lock` guards the SQLite connection."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        cfg.paths.cache.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cfg.paths.cache / "llm.sqlite", check_same_thread=False)
        self._lock = threading.Lock()
        self.db.execute(SCHEMA)
        if "base_url" not in {r[1] for r in self.db.execute("PRAGMA table_info(calls)")}:
            # D8: which server answered; not part of the key. Old rows stay NULL.
            self.db.execute("ALTER TABLE calls ADD COLUMN base_url TEXT")
        self.db.commit()
        self.http = httpx.Client(timeout=http_timeout(cfg.llm), headers=auth_headers(cfg))
        per_minute = cfg.llm.max_requests_per_minute
        self.limiter = RateLimiter(per_minute) if per_minute else None

    def close(self) -> None:
        self.db.close()
        self.http.close()

    def with_max_tokens(self, max_tokens: int) -> LLMClient:
        """A client sharing this one's cache, lock, HTTP client and pacing that asks with another answer budget.

        `llm.max_tokens` is part of the request and so of the cache key: its answers get their own cache entries and
        this client's keys do not change. Close only the original."""
        twin = copy.copy(self)
        twin.cfg = self.cfg.model_copy(update={"llm": self.cfg.llm.model_copy(update={"max_tokens": max_tokens})})
        return twin

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # the part of the request that defines the answer; everything here is in the cache key
    def _request(self, prompt: Prompt, user_text: str) -> dict[str, Any]:
        llm = self.cfg.llm
        think = think_switch(llm)
        req: dict[str, Any] = {
            "model": llm.model,
            "revision": llm.revision,
            "prompt_version": prompt.version,
            "think": think,
            "options": {
                "temperature": llm.temperature,
                "top_p": llm.top_p,
                "top_k": llm.top_k,
                "max_tokens": llm.max_tokens,
                "seed": self.cfg.seed,
            },
            "messages": [{"role": "system", "content": prompt.system}, {"role": "user", "content": user_text}],
        }
        req["api"] = "openai"  # part of the cache key: changing it would drop every cached answer
        if llm.omit_params or llm.extra_body:  # they change the request, so the answer; absent = the old key
            req["body_overrides"] = {"omit": sorted(llm.omit_params), "extra": llm.extra_body}
        return req

    def _cached(self, key: str) -> CallResult | None:
        with self._lock:
            row = self.db.execute(
                "SELECT raw, thinking, parsed_json, prompt_tokens, completion_tokens, seconds, "
                "done_reason FROM calls WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        parsed = json.loads(row[2]) if row[2] else None
        return CallResult(key, parsed, row[0], row[1], row[3], row[4], row[5], row[6], cache_hit=True)

    def call(self, prompt: Prompt, **fields: str) -> CallResult:
        user_text = prompt.user.substitute(**fields)
        req = self._request(prompt, user_text)
        key = sha256_text(json.dumps(req, sort_keys=True, ensure_ascii=False))
        if hit := self._cached(key):
            log.debug("llm %s %s: cache hit", prompt.version, key[:12])
            return hit

        llm = self.cfg.llm
        body = chat_body(llm, req["messages"], req["think"], req["options"])
        data, seconds = post_chat(self.http, llm, body, self.cfg.config_file, self.limiter)
        ans = parse_answer(data)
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
        with self._lock:
            stored = self.db.execute(
                "INSERT OR IGNORE INTO calls (key, prompt_version, model, request_json, raw, thinking, parsed_json, "
                "prompt_tokens, completion_tokens, seconds, done_reason, called_at, base_url) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                    server_of(self.cfg.llm.base_url),
                ),
            )
            self.db.commit()
        if not stored.rowcount and (first := self._cached(key)):  # the same prompt was asked twice at once
            return first  # the stored answer, so a re-run gives the same result
        log.debug(
            "llm %s %s: %.1fs, %s+%s tokens, done=%s, parsed=%s",
            prompt.version,
            key[:12],
            seconds,
            res.prompt_tokens,
            res.completion_tokens,
            res.done_reason,
            parsed is not None,
        )
        return res

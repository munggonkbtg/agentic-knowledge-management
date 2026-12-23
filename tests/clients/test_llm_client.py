"""LLMClient against a scripted HTTP stand-in: caching, retries, response validation, cache-key stability, the
OpenAI-compatible wire format and the errors shown when the server cannot be reached."""

from __future__ import annotations

import json
import re
import threading
from string import Template

import httpx
import pytest

from conftest import ScriptedHTTP, chat_answer
from depgraph.clients import llm
from depgraph.clients.llm import LLMClient, LLMError, Prompt, in_order
from depgraph.core.config import Config
from depgraph.core.files import sha256_text

PROBE = Prompt(name="probe_v1", version="probe_v1@000000000000", system="You answer in JSON.", user=Template("Q: $q\n"))


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    return slept


@pytest.fixture
def client(cfg: Config):
    with LLMClient(cfg) as c:
        yield c


def test_thinking_effort_is_sent_and_in_the_cache_key(make_config):
    cfg = make_config(llm={"thinking": True, "reasoning_effort": "low"})
    with LLMClient(cfg) as c:
        assert c._request(PROBE, "u")["think"] == "low"
        c.http = ScriptedHTTP(chat_answer("{}"))  # type: ignore[assignment]
        c.call(PROBE, q="x")
        body = c.http.posts[0][1]  # type: ignore[attr-defined]
    assert body["chat_template_kwargs"] == {"enable_thinking": True} and body["reasoning_effort"] == "low"


def test_effort_none_switches_thinking_off_and_has_its_own_cache_key(make_config, client: LLMClient):
    cfg = make_config(llm={"thinking": False, "reasoning_effort": "none"})
    with LLMClient(cfg) as c:
        assert c._request(PROBE, "u")["think"] == "none" and client._request(PROBE, "u")["think"] is False
        c.http = ScriptedHTTP(chat_answer("{}"))  # type: ignore[assignment]
        c.call(PROBE, q="x")
        body = c.http.posts[0][1]  # type: ignore[attr-defined]
    assert body["chat_template_kwargs"] == {"enable_thinking": False} and body["reasoning_effort"] == "none"


def test_cache_key_marks_the_api_and_has_no_context_length(client: LLMClient):
    req = client._request(PROBE, "u")
    assert req["api"] == "openai" and "num_ctx" not in req["options"]


def test_cache_key_is_stable(client: LLMClient):
    """Pinned keys for the conftest config (re-pinned when the backend became OpenAI-compatible): if this
    fails, every cached answer in cache/llm.sqlite is asked again."""

    req = client._request(PROBE, PROBE.user.substitute(q="x"))
    key = sha256_text(json.dumps(req, sort_keys=True, ensure_ascii=False))
    assert key == "3eb2ae3a0ef8d857012ad3f93c203d974fdde8e4668617a6dd7b857fff6c6da7"


def test_server_errors_and_transport_errors_are_retried(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(  # type: ignore[assignment]
        httpx.ConnectError("refused"), 429, chat_answer('{"depends": "yes"}')
    )
    res = client.call(PROBE, q="x")
    assert res.parsed == {"depends": "yes"}
    backoff = client.cfg.llm.retry_backoff_s
    assert sleeps == [backoff * 1, backoff * 2]


def test_gives_up_after_the_configured_attempts_without_a_final_sleep(make_config, sleeps: list[float]):
    with LLMClient(make_config(llm={"max_attempts": 4, "retry_backoff_s": 1.5})) as c:
        c.http = ScriptedHTTP(*([500] * 4))  # type: ignore[assignment]
        with pytest.raises(LLMError, match="after 4 attempts"):
            c.call(PROBE, q="x")
        assert c.db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0  # errors are not cached
    assert sleeps == [1.5, 3.0, 4.5]  # k * retry_backoff_s after attempt k, none after the last


def test_unknown_model_is_not_retried_and_points_to_llm_model(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(404)  # type: ignore[assignment]
    with pytest.raises(LLMError) as e:
        client.call(PROBE, q="x")
    assert "HTTP 404" in str(e.value) and re.search("'test-model:q4'.*LLM_MODEL", str(e.value))
    assert sleeps == []  # a client error is not retried


@pytest.mark.parametrize("body", [{"done": True}, "not json at all", [1, 2]])
def test_unusable_response_raises_and_is_not_cached(client: LLMClient, sleeps: list[float], body: object):
    client.http = ScriptedHTTP(body)  # type: ignore[assignment]
    with pytest.raises(LLMError):
        client.call(PROBE, q="x")
    assert client.db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0


def test_unparseable_answer_is_cached_as_parse_failure(client: LLMClient):
    client.http = ScriptedHTTP(chat_answer("I think the answer is yes"))  # type: ignore[assignment]
    assert client.call(PROBE, q="x").parsed is None
    again = client.call(PROBE, q="x")  # reproduced from the cache, not asked again
    assert again.cache_hit and again.parsed is None


def test_connect_timeout_is_separate_from_the_generation_timeout(make_config):
    with LLMClient(make_config(llm={"timeout_s": 600, "connect_timeout_s": 4})) as c:
        assert c.http.timeout.connect == 4 and c.http.timeout.read == 600


def test_unreachable_server_names_the_url_the_vpn_and_the_setting(client: LLMClient, sleeps: list[float]):
    attempts = client.cfg.llm.max_attempts
    client.http = ScriptedHTTP(*([httpx.ConnectError("No route to host")] * attempts))  # type: ignore[assignment]
    with pytest.raises(LLMError) as e:
        client.call(PROBE, q="x")
    msg = str(e.value)
    assert "cannot reach the LLM at http://llm.invalid:8000/v1" in msg and f"after {attempts} attempts" in msg
    assert "VPN" in msg and "LLM_BASE_URL" in msg and "test.yaml" in msg


def test_read_timeout_says_the_server_is_slow_not_unreachable(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(httpx.ReadTimeout("slow"), 200)  # type: ignore[assignment]
    with pytest.raises(LLMError, match=r"no answer from the LLM at .* within timeout_s=600s \(1 attempt,"):
        client.call(PROBE, q="x")
    assert sleeps == []  # not retried: the server may still be working on the first request


# ---------------------------------------------------------------- wire format


@pytest.fixture
def oai(make_config):
    cfg = make_config(llm={"base_url": "http://llm-host.invalid:8000/v1/"})
    with LLMClient(cfg) as c:
        yield c


def test_openai_request_goes_to_chat_completions_with_mapped_sampling(oai: LLMClient):
    oai.http = ScriptedHTTP(chat_answer("{}"))  # type: ignore[assignment]
    oai.call(PROBE, q="x")
    url, body = oai.http.posts[0]  # type: ignore[attr-defined]
    assert url == "http://llm-host.invalid:8000/v1/chat/completions"  # trailing slash of base_url dropped
    assert body == {
        "model": "test-model:q4",
        "messages": [
            {"role": "system", "content": "You answer in JSON."},
            {"role": "user", "content": "Q: x\n"},
        ],
        "stream": False,
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "seed": 13,
        "max_tokens": 256,
        "chat_template_kwargs": {"enable_thinking": False},
    }  # no num_ctx: the server's own context length applies
    assert "revision" not in body and "prompt_version" not in body  # cache-key fields are never sent


def test_openai_answer_is_parsed_and_cached(oai: LLMClient):
    oai.http = ScriptedHTTP(chat_answer('<think>x</think>{"depends": "yes"}', reasoning="r"))  # type: ignore[assignment]
    res = oai.call(PROBE, q="x")
    assert res.parsed == {"depends": "yes"} and res.thinking == "r" and not res.cache_hit
    assert (res.prompt_tokens, res.completion_tokens, res.done_reason) == (120, 30, "stop")
    again = oai.call(PROBE, q="x")  # the script is empty: a second HTTP call would fail the test
    assert again.cache_hit and again.parsed == res.parsed and again.key == res.key


@pytest.mark.parametrize("body", [{"choices": []}, {"message": {"content": "{}"}}, {"choices": [{"text": "{}"}]}])
def test_openai_unusable_response_raises(oai: LLMClient, body: object):
    oai.http = ScriptedHTTP(body)  # type: ignore[assignment]
    with pytest.raises(LLMError, match=r"choices\[0\]\.message"):
        oai.call(PROBE, q="x")


def test_cache_key_ignores_base_url(make_config):
    def key(c: LLMClient) -> str:
        return sha256_text(json.dumps(c._request(PROBE, "u"), sort_keys=True))

    with LLMClient(make_config(llm={"base_url": "http://a.invalid/v1"})) as a:
        ka = key(a)
    with LLMClient(make_config(llm={"base_url": "http://b.invalid:9/v1"})) as b:
        assert key(b) == ka


# ---------------------------------------------------------------- API key


def test_no_api_key_sends_no_auth_header(cfg: Config):
    assert llm.auth_headers(cfg) == {}


def test_api_key_goes_in_the_configured_header_and_never_into_the_config(make_config, tmp_path):
    (tmp_path / ".env").write_text("LLM_API_KEY=sk-test-123\nLLM_API_KEY_HEADER=x-bf-vk\n", encoding="utf-8")
    cfg = make_config()
    assert llm.auth_headers(cfg) == {"x-bf-vk": "sk-test-123"}
    assert "sk-test-123" not in json.dumps(cfg.dump())
    with LLMClient(cfg) as c:
        assert c.http.headers["x-bf-vk"] == "sk-test-123"


def test_authorization_header_uses_bearer(make_config, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-shell")
    assert llm.auth_headers(make_config()) == {"Authorization": "Bearer sk-shell"}


def test_a_write_timeout_is_retried(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(httpx.WriteTimeout("stalled"), chat_answer("{}"))  # type: ignore[assignment]
    client.call(PROBE, q="x")
    assert len(sleeps) == 1  # the server never got the whole request: safe to send again


# ---------------------------------------------------------------- several calls at once


def test_in_order_asks_alone_first_then_at_once_and_keeps_the_order():
    together = threading.Barrier(3, timeout=10)  # passes only when three calls run at the same time
    started: list[int] = []

    def ask(x: int) -> int:
        started.append(x)
        if x >= 2:
            together.wait()
        return x * 10

    answers = in_order(ask, range(5), alone=2, workers=3)
    assert [next(answers), next(answers)] == [0, 10] and started == [0, 1]  # a stop here sends nothing more
    assert list(answers) == [20, 30, 40]


def test_in_order_drops_the_waiting_calls_after_an_error():
    started: list[int] = []

    def ask(x: int) -> int:
        started.append(x)
        raise LLMError("down")

    with pytest.raises(LLMError):
        list(in_order(ask, range(500), alone=0, workers=2))
    assert len(started) < 500


def test_threads_share_one_client_and_one_answer_per_prompt(client: LLMClient):
    both_asked = threading.Barrier(2, timeout=10)

    class Server:
        def post(self, url: str, json: dict) -> httpx.Response:  # noqa: A002 - mirrors httpx
            both_asked.wait()  # both calls missed the cache
            body = chat_answer(f'{{"thread": {threading.get_ident()}}}')
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))

        def close(self) -> None:
            pass

    client.http = Server()  # type: ignore[assignment]
    a, b = in_order(lambda _: client.call(PROBE, q="same"), [1, 2], alone=0, workers=2)
    assert a.raw == b.raw == client.call(PROBE, q="same").raw  # the stored answer, also for the slower call


# ---------------------------------------------------------------- request pacing (llm.max_requests_per_minute)


class FakeClock:
    """Time that moves only when someone sleeps; safe to share between threads."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []
        self._lock = threading.Lock()

    def clock(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, s: float) -> None:
        with self._lock:
            self.slept.append(s)
            self.now += s


def test_limiter_lets_n_requests_start_in_a_minute_and_holds_the_next_one_60_s():
    t = FakeClock()
    limiter = llm.RateLimiter(3, clock=t.clock, sleep=t.sleep)
    starts = []
    for _ in range(4):
        limiter.acquire()
        starts.append(t.clock())
    assert starts == [0.0, 0.0, 0.0, 60.0]


def test_limiter_never_lets_more_than_n_start_in_any_60_s_across_threads():
    t = FakeClock()
    limiter = llm.RateLimiter(4, clock=t.clock, sleep=t.sleep)
    starts: list[float] = []
    lock = threading.Lock()

    def ask(_: int) -> None:
        limiter.acquire()
        with lock:
            starts.append(t.clock())

    list(in_order(ask, list(range(25)), alone=0, workers=5))
    starts.sort()
    assert len(starts) == 25
    assert all(sum(s <= x < s + 60 for x in starts) <= 4 for s in starts)
    assert starts[-1] >= 6 * 60  # 25 starts at 4 a minute need at least 6 full windows


def test_client_paces_retries_but_not_cache_hits(make_config, sleeps: list[float]):
    t = FakeClock()
    with LLMClient(make_config(llm={"max_requests_per_minute": 1, "retry_backoff_s": 0})) as c:
        c.limiter = llm.RateLimiter(1, clock=t.clock, sleep=t.sleep)
        c.http = ScriptedHTTP(500, chat_answer("{}"))  # type: ignore[assignment]
        c.call(PROBE, q="x")  # the retry is a second request: it waits for the next minute
        assert t.slept == [60.0]
        for _ in range(5):
            assert c.call(PROBE, q="x").cache_hit  # served from the cache: no request, no wait
        assert t.slept == [60.0] and len(c.http.posts) == 2  # type: ignore[attr-defined]


def test_no_limit_means_no_limiter_and_no_wait(client: LLMClient, sleeps: list[float]):
    assert client.limiter is None
    client.http = ScriptedHTTP(*[chat_answer("{}")] * 3)  # type: ignore[assignment]
    for q in "abc":
        client.call(PROBE, q=q)
    assert sleeps == []


def test_the_limit_is_not_in_the_cache_key(make_config, client: LLMClient):
    with LLMClient(make_config(llm={"max_requests_per_minute": 10})) as paced:
        assert paced._request(PROBE, "u") == client._request(PROBE, "u")


class _Http429:
    """429 with the given headers, then a good answer."""

    def __init__(self, headers: dict[str, str]):
        self.headers, self.posts = headers, 0

    def post(self, url: str, json: dict) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.posts += 1
        request = httpx.Request("POST", url)
        if self.posts == 1:
            return httpx.Response(429, headers=self.headers, text="slow down", request=request)
        return httpx.Response(200, json=chat_answer("{}"), request=request)

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({"Retry-After": "17"}, 17.0), ({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, None), ({}, None)],
)
def test_429_waits_for_retry_after_seconds_else_the_backoff(client: LLMClient, sleeps: list[float], headers, expected):
    client.http = _Http429(headers)  # type: ignore[assignment]
    client.call(PROBE, q="x")
    assert sleeps == [expected if expected is not None else client.cfg.llm.retry_backoff_s]


def test_with_max_tokens_shares_the_cache_and_has_its_own_keys(client: LLMClient):
    twin = client.with_max_tokens(4096)
    assert twin.db is client.db and twin.http is client.http and twin.limiter is client.limiter
    assert client.cfg.llm.max_tokens == 256 and twin.cfg.llm.max_tokens == 4096  # the original is unchanged
    assert twin._request(PROBE, "u")["options"]["max_tokens"] == 4096
    client.http = ScriptedHTTP(chat_answer('{"n": 1}'), chat_answer('{"n": 2}'))  # type: ignore[assignment]
    twin.http = client.http
    assert client.call(PROBE, q="x").parsed == {"n": 1} and twin.call(PROBE, q="x").parsed == {"n": 2}
    assert client.call(PROBE, q="x").cache_hit and twin.call(PROBE, q="x").cache_hit


def test_omit_params_and_extra_body_change_the_request_and_only_then_the_cache_key(make_config, client: LLMClient):
    opts = {"temperature": 0.7, "top_k": 20, "max_tokens": 64}
    plain = llm.chat_body(client.cfg.llm, [], False, opts)
    assert plain["top_k"] == 20 and "chat_template_kwargs" in plain
    assert "body_overrides" not in client._request(PROBE, "x")  # default: the request, so the key, as before

    cfg = make_config(
        llm={
            "omit_params": ["top_k", "chat_template_kwargs", "max_tokens"],
            "extra_body": {"max_completion_tokens": 64},
        }
    )
    body = llm.chat_body(cfg.llm, [], False, opts)
    assert "top_k" not in body and "chat_template_kwargs" not in body and "max_tokens" not in body
    assert body["max_completion_tokens"] == 64 and body["temperature"] == 0.7
    with LLMClient(cfg) as strict:
        req = strict._request(PROBE, "x")
    assert req["body_overrides"] == {
        "omit": ["chat_template_kwargs", "max_tokens", "top_k"],
        "extra": {"max_completion_tokens": 64},
    }

"""LLMClient against a scripted HTTP stand-in: caching, retries, response validation, cache-key stability."""

from __future__ import annotations

import json
from string import Template

import httpx
import pytest

from conftest import ScriptedHTTP, chat_answer
from depgraph.config import Config
from depgraph.core.hashing import sha256_text
from depgraph.infra import llm
from depgraph.infra.llm import MAX_ATTEMPTS, LLMClient, LLMError, Prompt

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


def test_answer_is_parsed_cached_and_not_asked_again(client: LLMClient):
    client.http = ScriptedHTTP(chat_answer('{"depends": "no"}', thinking="hmm"))  # type: ignore[assignment]
    first = client.call(PROBE, q="x")
    assert first.parsed == {"depends": "no"} and not first.cache_hit
    assert first.thinking == "hmm" and first.prompt_tokens == 120 and first.done_reason == "stop"
    second = client.call(PROBE, q="x")  # the script is empty: a second HTTP call would fail the test
    assert second.cache_hit and second.parsed == first.parsed and second.key == first.key


def test_request_body_uses_native_api_and_config_sampling(client: LLMClient):
    client.http = ScriptedHTTP(chat_answer("{}"))  # type: ignore[assignment]
    client.call(PROBE, q="x")
    url, body = client.http.posts[0]  # type: ignore[attr-defined]
    assert url.endswith("/api/chat") and body["stream"] is False and body["think"] is False
    assert body["options"] == {
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "num_ctx": 4096,
        "num_predict": 256,
        "seed": 13,
    }
    assert "revision" not in body and "prompt_version" not in body  # cache-key fields are never sent


def test_thinking_sends_reasoning_effort(make_config):
    cfg = make_config(llm={"thinking": True, "reasoning_effort": "low"})
    with LLMClient(cfg) as c:
        assert c._request(PROBE, "u")["think"] == "low"


def test_cache_key_is_stable(client: LLMClient):
    """Pinned keys for the conftest config: if this fails, every cached answer in cache/llm.sqlite is asked again."""

    def key(repeat: int) -> str:
        req = client._request(PROBE, PROBE.user.substitute(q="x"), repeat)
        return sha256_text(json.dumps(req, sort_keys=True, ensure_ascii=False))

    assert key(0) == "20477a07d8a7f90b3bae4719cccb8247c96077f7273d66c9c71039d99aac0a6a"
    assert key(2) == "7a8bc1fac05f2359f9f7a0d3e5d755da92ec8ae46f3d86dfffcdf627e799aa92"


def test_repeat_zero_shares_the_pipeline_key_and_repeats_do_not(client: LLMClient):
    r0 = client._request(PROBE, "u", 0)
    r1 = client._request(PROBE, "u", 1)
    assert "repeat" not in r0 and r1["repeat"] == 1 and r1["options"]["seed"] == 14


def test_server_errors_and_transport_errors_are_retried(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(  # type: ignore[assignment]
        httpx.ConnectError("refused"), 503, chat_answer('{"depends": "yes"}')
    )
    res = client.call(PROBE, q="x")
    assert res.parsed == {"depends": "yes"}
    assert sleeps == [llm.RETRY_BACKOFF_S * 1, llm.RETRY_BACKOFF_S * 2]


def test_gives_up_after_max_attempts_without_a_final_sleep(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(*([500] * MAX_ATTEMPTS))  # type: ignore[assignment]
    with pytest.raises(LLMError, match=f"after {MAX_ATTEMPTS} attempts"):
        client.call(PROBE, q="x")
    assert len(sleeps) == MAX_ATTEMPTS - 1
    assert client.db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0  # errors are not cached


def test_client_errors_are_not_retried(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(404)  # type: ignore[assignment]
    with pytest.raises(LLMError, match="HTTP 404"):
        client.call(PROBE, q="x")
    assert sleeps == []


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


def test_unload_is_best_effort(client: LLMClient):
    client.http = ScriptedHTTP(httpx.ConnectError("down"))  # type: ignore[assignment]
    client.unload()  # must not raise


def test_only_ollama_is_supported(make_config):
    with pytest.raises(SystemExit, match="only 'ollama'"):
        LLMClient(make_config(llm={"api": "openai"}))

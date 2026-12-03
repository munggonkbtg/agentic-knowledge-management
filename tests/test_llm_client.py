"""LLMClient against a scripted HTTP stand-in: caching, retries, response validation, cache-key stability,
both wire formats (Ollama native, OpenAI-compatible) and the errors shown when the server cannot be reached."""

from __future__ import annotations

import json
from string import Template

import httpx
import pytest
from pydantic import ValidationError

from conftest import ScriptedHTTP, chat_answer, openai_answer
from depgraph.config import Config
from depgraph.core.hashing import sha256_text
from depgraph.infra import llm
from depgraph.infra.llm import LLMClient, LLMError, Prompt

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
    backoff = client.cfg.llm.retry_backoff_s
    assert sleeps == [backoff * 1, backoff * 2]


def test_gives_up_after_max_attempts_without_a_final_sleep(client: LLMClient, sleeps: list[float]):
    attempts = client.cfg.llm.max_attempts
    client.http = ScriptedHTTP(*([500] * attempts))  # type: ignore[assignment]
    with pytest.raises(LLMError, match=f"after {attempts} attempts"):
        client.call(PROBE, q="x")
    assert len(sleeps) == attempts - 1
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


def test_retries_and_backoff_come_from_the_config(make_config, sleeps: list[float]):
    with LLMClient(make_config(llm={"max_attempts": 2, "retry_backoff_s": 1.5})) as c:
        c.http = ScriptedHTTP(500, 500)  # type: ignore[assignment]
        with pytest.raises(LLMError, match="after 2 attempts"):
            c.call(PROBE, q="x")
    assert sleeps == [1.5]


def test_connect_timeout_is_separate_from_the_generation_timeout(make_config):
    with LLMClient(make_config(llm={"timeout_s": 600, "connect_timeout_s": 4})) as c:
        assert c.http.timeout.connect == 4 and c.http.timeout.read == 600


def test_unreachable_server_names_the_url_the_vpn_and_the_setting(client: LLMClient, sleeps: list[float]):
    attempts = client.cfg.llm.max_attempts
    client.http = ScriptedHTTP(*([httpx.ConnectError("No route to host")] * attempts))  # type: ignore[assignment]
    with pytest.raises(LLMError) as e:
        client.call(PROBE, q="x")
    msg = str(e.value)
    assert "cannot reach the LLM at http://ollama.invalid:11434" in msg and f"after {attempts} attempts" in msg
    assert "VPN" in msg and "LLM_BASE_URL" in msg and "test.yaml" in msg


def test_read_timeout_says_the_server_is_slow_not_unreachable(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(*([httpx.ReadTimeout("slow")] * client.cfg.llm.max_attempts))  # type: ignore[assignment]
    with pytest.raises(LLMError, match="no answer from the LLM at .* within timeout_s=600s"):
        client.call(PROBE, q="x")


def test_unknown_model_points_to_llm_model(client: LLMClient, sleeps: list[float]):
    client.http = ScriptedHTTP(404)  # type: ignore[assignment]
    with pytest.raises(LLMError, match="'test-model:q4'.*LLM_MODEL"):
        client.call(PROBE, q="x")


def test_unknown_api_is_rejected(make_config):
    with pytest.raises(ValidationError, match="'ollama' or 'openai'"):
        make_config(llm={"api": "gemini"})


# ---------------------------------------------------------------- OpenAI-compatible servers


@pytest.fixture
def oai(make_config):
    cfg = make_config(llm={"api": "openai", "base_url": "http://llm-host.invalid:8000/v1/"})
    with LLMClient(cfg) as c:
        yield c


def test_openai_request_goes_to_chat_completions_with_mapped_sampling(oai: LLMClient):
    oai.http = ScriptedHTTP(openai_answer("{}"))  # type: ignore[assignment]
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


def test_openai_thinking_with_effort(make_config):
    cfg = make_config(llm={"api": "openai", "thinking": True, "reasoning_effort": "low"})
    with LLMClient(cfg) as c:
        c.http = ScriptedHTTP(openai_answer("{}"))  # type: ignore[assignment]
        c.call(PROBE, q="x")
        body = c.http.posts[0][1]  # type: ignore[attr-defined]
    assert body["chat_template_kwargs"] == {"enable_thinking": True} and body["reasoning_effort"] == "low"


def test_openai_answer_is_parsed_and_cached(oai: LLMClient):
    oai.http = ScriptedHTTP(openai_answer('<think>x</think>{"depends": "yes"}', reasoning="r"))  # type: ignore[assignment]
    res = oai.call(PROBE, q="x")
    assert res.parsed == {"depends": "yes"} and res.thinking == "r"
    assert (res.prompt_tokens, res.completion_tokens, res.done_reason) == (90, 12, "stop")
    assert oai.call(PROBE, q="x").cache_hit


@pytest.mark.parametrize("body", [{"choices": []}, {"message": {"content": "{}"}}, {"choices": [{"text": "{}"}]}])
def test_openai_unusable_response_raises(oai: LLMClient, body: object):
    oai.http = ScriptedHTTP(body)  # type: ignore[assignment]
    with pytest.raises(LLMError, match=r"choices\[0\]\.message"):
        oai.call(PROBE, q="x")


def test_openai_cache_key_differs_from_ollama_and_ignores_base_url(client: LLMClient, make_config):
    def key(c: LLMClient) -> str:
        return sha256_text(json.dumps(c._request(PROBE, "u"), sort_keys=True))

    a_cfg = make_config(llm={"api": "openai", "base_url": "http://a.invalid/v1"})
    b_cfg = make_config(llm={"api": "openai", "base_url": "http://b.invalid:9/v1"})
    with LLMClient(a_cfg) as a, LLMClient(b_cfg) as b:
        assert key(a) == key(b) != key(client)
    assert "api" not in client._request(PROBE, "u")  # Ollama keys are unchanged (see test_cache_key_is_stable)


def test_openai_unload_is_a_no_op(oai: LLMClient):
    oai.http = ScriptedHTTP()  # type: ignore[assignment]  # any HTTP call would fail the test
    oai.unload()


# ---------------------------------------------------------------- API key (decision 58)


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

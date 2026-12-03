"""`check_llm` (G0 and `depgraph check-llm`) and the CLI's handling of an unreachable LLM server. No network."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from conftest import ScriptedHTTP, chat_answer, openai_answer
from depgraph import cli
from depgraph.config import Config
from depgraph.infra import envcheck, llm
from depgraph.infra.envcheck import check_llm


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


def install(monkeypatch: pytest.MonkeyPatch, models: Any, *chat: Any) -> list[str]:
    """models: the models-list response (dict, int status or exception); chat: scripted chat responses."""
    gets: list[str] = []

    def fake_get(url: str, timeout: Any, headers: dict[str, str]) -> httpx.Response:
        gets.append(url)
        sent_headers.append(headers)
        if isinstance(models, Exception):
            raise models
        if isinstance(models, int):
            return httpx.Response(models, text="nope", request=httpx.Request("GET", url))
        return httpx.Response(200, json=models, request=httpx.Request("GET", url))

    monkeypatch.setattr(envcheck.httpx, "get", fake_get)
    scripted = ScriptedHTTP(*chat)
    monkeypatch.setattr(envcheck.httpx, "Client", lambda timeout, headers: _Ctx(scripted))
    return gets


sent_headers: list[dict[str, str]] = []  # headers of every models GET, across tests


class _Ctx:
    def __init__(self, inner: ScriptedHTTP):
        self.inner = inner

    def __enter__(self) -> ScriptedHTTP:
        return self.inner

    def __exit__(self, *exc: object) -> None:
        pass


def test_ollama_ok(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    gets = install(monkeypatch, {"models": [{"name": "test-model:q4"}]}, chat_answer("OK"))
    res = check_llm(cfg)
    assert res["ok"] and res["api"] == "ollama" and res["smoke_call"]["content"] == "OK"
    assert gets == ["http://ollama.invalid:11434/api/tags"]


def test_openai_ok(make_config, monkeypatch: pytest.MonkeyPatch):
    cfg = make_config(llm={"api": "openai", "base_url": "http://llm.invalid:8000/v1"})
    gets = install(monkeypatch, {"object": "list", "data": [{"id": "test-model:q4"}]}, openai_answer("OK"))
    res = check_llm(cfg)
    assert res["ok"] and res["models_listed"] == ["test-model:q4"] and res["smoke_call"]["completion_tokens"] == 12
    assert gets == ["http://llm.invalid:8000/v1/models"]


def test_vpn_down_gives_a_clear_error(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    install(monkeypatch, httpx.ConnectTimeout("timed out"))
    res = check_llm(cfg)
    assert res["ok"] is False and "VPN" in res["error"] and "LLM_BASE_URL" in res["error"]


def test_model_not_served(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    install(monkeypatch, {"models": [{"name": "other:7b"}]})
    res = check_llm(cfg)
    assert res["ok"] is False and "LLM_MODEL" in res["error"] and res["models_listed"] == ["other:7b"]


def test_openai_404_hints_at_v1(make_config, monkeypatch: pytest.MonkeyPatch):
    install(monkeypatch, 404)
    res = check_llm(make_config(llm={"api": "openai", "base_url": "http://llm.invalid:8000"}))
    assert res["ok"] is False and "/v1" in res["error"]


def test_smoke_call_failure_is_reported(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    install(monkeypatch, {"models": [{"name": "test-model:q4"}]}, *([httpx.ConnectError("reset")] * 3))
    res = check_llm(cfg)
    assert res["ok"] is False and "cannot reach the LLM" in res["error"]


# ---------------------------------------------------------------- CLI


def test_cli_check_llm_exit_codes(cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    install(monkeypatch, {"models": [{"name": "test-model:q4"}]}, chat_answer("OK"))
    assert cli.main(["--config", str(cfg.config_file), "check-llm"]) == 0
    install(monkeypatch, httpx.ConnectError("No route to host"))
    assert cli.main(["--config", str(cfg.config_file), "check-llm"]) == 2
    assert "VPN" in capsys.readouterr().err


def test_cli_stage_with_unreachable_llm_exits_2_without_traceback(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
):
    from depgraph.pipeline import g3_depends_within

    def boom(_: Config) -> dict:
        raise llm.LLMError("cannot reach the LLM at http://x (ConnectError). Is the VPN connected ...")

    monkeypatch.setattr(g3_depends_within, "run_g3", boom)
    assert cli.main(["--config", str(cfg.config_file), "g3"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("LLM error: cannot reach the LLM") and "Traceback" not in err


def test_api_key_header_is_sent_and_not_reported(make_config, tmp_path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / ".env").write_text("LLM_API_KEY=sk-test-123\nLLM_API_KEY_HEADER=x-bf-vk\n", encoding="utf-8")
    cfg = make_config(llm={"api": "openai", "base_url": "http://llm.invalid:8000/v1"})
    install(monkeypatch, {"data": [{"id": "test-model:q4"}]}, openai_answer("OK"))
    res = check_llm(cfg)
    assert res["ok"] and sent_headers[-1] == {"x-bf-vk": "sk-test-123"}
    assert res["auth"] == "LLM_API_KEY in header x-bf-vk" and "sk-test-123" not in str(res)


def test_401_hints_at_the_api_key(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    install(monkeypatch, 401)
    res = check_llm(cfg)
    assert res["ok"] is False and "LLM_API_KEY" in res["error"]

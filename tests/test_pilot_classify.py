"""experiments/impact/classify.py against a fake OpenAI-compatible server on localhost (no real LLM)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from tests.conftest import chat_answer

from depgraph.clients.llm import load_prompt
from depgraph.core.config import Config
from impact.classify import PROMPT, classify, make_client, usage_report

UNITS = [("d/a.md#s1", "The limit is 5."), ("d/b.md#s2", "Use the old flag.")]


class FakeLLM:
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.answers: list[str] = []
        self.cut = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server's name
                fake.bodies.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
                answer = chat_answer(fake.answers.pop(0))
                if fake.cut:  # the server says the answer hit the token limit
                    answer["choices"][0]["finish_reason"] = "length"
                    answer["usage"]["completion_tokens"] = 4096
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"


@pytest.fixture
def fake() -> Iterator[FakeLLM]:
    f = FakeLLM()
    yield f
    f.server.shutdown()
    f.server.server_close()


@pytest.fixture
def cfg(make_config: Callable[..., Config], fake: FakeLLM) -> Config:
    return make_config(llm={"base_url": fake.url, "temperature": 0})


def _answer(cls: str, ids: list[str], quote: str = "The limit is now 9.") -> str:
    return json.dumps({"classification": cls, "evidence_unit_ids": ids, "quote": quote})


def test_one_call_per_upload_with_temperature_0_seed_and_cache(cfg: Config, fake: FakeLLM) -> None:
    prompt = load_prompt(cfg.paths.prompts, PROMPT)
    fake.answers = [_answer("superseding", ["d/a.md#s1"])]
    with make_client(cfg) as client:
        got = classify(client, prompt, "# Doc\nThe limit is now 9.", "existing_knowledge_update", UNITS)
    assert got["classification"] == "superseding" and got["evidence_unit_ids"] == ["d/a.md#s1"]
    assert got["quote"] == "The limit is now 9." and got["error"] is None and got["llm"]["cache_hit"] is False
    (body,) = fake.bodies  # one request
    assert body["temperature"] == 0 and body["seed"] == cfg.seed and body["model"] == cfg.llm.model
    user = body["messages"][1]["content"]
    assert "existing_knowledge_update" in user and "The limit is now 9." in user
    assert "[d/a.md#s1]\nThe limit is 5." in user and "[d/b.md#s2]" in user and "${" not in user
    with make_client(cfg) as client:  # the same upload again: answered from the cache, nothing sent
        again = classify(client, prompt, "# Doc\nThe limit is now 9.", "existing_knowledge_update", UNITS)
    assert len(fake.bodies) == 1 and again["llm"]["cache_hit"] is True
    assert again["classification"] == "superseding"


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ("not json at all", "unparsable: not a JSON object"),
        (_answer("unrelated", []), "invalid: is not one of"),
        (_answer("conflicting", ["d/zzz.md#s9"]), "invalid: not among the units shown"),
        (json.dumps({"classification": "additive", "evidence_unit_ids": "d/a.md#s1"}), "invalid: not a list"),
    ],
)
def test_unusable_answers_are_no_answer_with_a_reason(cfg: Config, fake: FakeLLM, answer: str, error: str) -> None:
    fake.answers = [answer]
    with make_client(cfg) as client:
        got = classify(client, load_prompt(cfg.paths.prompts, PROMPT), "doc", "new_knowledge", UNITS)
    kind, _, text = error.partition(": ")
    assert got["classification"] is None and got["failure"] == kind and text in got["error"]


def test_own_answer_limit_and_a_cut_answer_is_a_failure(cfg: Config, fake: FakeLLM) -> None:
    prompt = load_prompt(cfg.paths.prompts, PROMPT)
    # the part of the first answer that arrived happens to be valid JSON: it is still not an answer
    fake.answers = [_answer("superseding", ["d/a.md#s1"]), _answer("additive", [])]
    with make_client(cfg) as client:
        fake.cut = True
        bad = classify(client, prompt, "doc one", "new_knowledge", UNITS)
        fake.cut = False
        good = classify(client, prompt, "doc two", "new_knowledge", UNITS)
    assert cfg.llm.max_tokens == 256 and [b["max_tokens"] for b in fake.bodies] == [4096, 4096]
    assert bad["classification"] is None and bad["failure"] == "cut" and "4096" in bad["error"]
    assert good["classification"] == "additive" and good["failure"] is None
    report = usage_report([{"event_id": "e1", **bad}, {"event_id": "e2", **good}, {"event_id": "e3"}])
    assert report["calls"] == 2 and report["cut"] == 1 and report["failed_events"] == {"e1": "cut"}
    assert report["completion_tokens"] == {"min": 30, "median": 2063.0, "max": 4096} and report["max_tokens"] == [4096]


def test_long_inputs_are_cut_and_recorded(cfg: Config, fake: FakeLLM) -> None:
    fake.answers = [_answer("additive", [])]
    with make_client(cfg) as client:
        got = classify(client, load_prompt(cfg.paths.prompts, PROMPT), "x" * 50 + "QQDOC", "new_knowledge",
                       [("d/a.md#s1", "y" * 30 + "QQUNIT")], max_document_chars=50, max_unit_chars=30)  # fmt: skip
    user = fake.bodies[0]["messages"][1]["content"]
    assert "QQDOC" not in user and "QQUNIT" not in user and got["llm"]["document_cut"] is True
    assert got["classification"] == "additive"


def test_rate_limit_is_10_starts_per_5_minutes(cfg: Config) -> None:
    now, slept = [0.0], []

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    with make_client(cfg, clock=lambda: now[0], sleep=sleep) as client:
        for _ in range(10):
            client.limiter.acquire()
        assert slept == []
        client.limiter.acquire()  # the 11th start waits until the first is 5 minutes old
    assert slept == [300.0]


def test_refuses_a_config_that_is_not_temperature_0(make_config: Callable[..., Config]) -> None:
    with pytest.raises(ValueError, match="temperature 0"):
        make_client(make_config(llm={"temperature": 0.7}))

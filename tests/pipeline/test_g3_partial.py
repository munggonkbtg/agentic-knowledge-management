"""G3's partial judgements file: appended while G3 runs, removed after a finished step, kept after a stop or a crash,
and the previous final files left as they were (QA-016)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from conftest import chat_answer
from depgraph.clients import llm
from depgraph.core.config import Config
from depgraph.core.errors import LLMError, StopRuleError
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.pipeline.depends import PartialFile
from depgraph.pipeline.g3_depends_within import run_g3

N_SECTIONS = 12  # one page, window 5: 2 * (7 * 5 + 4 + 3 + 2 + 1) = 90 directed pairs


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [{"node_id": "d", "node_type": "Document", "doc_id": "d", "heading_path": ["Page"],
                                   "text": "..."}]  # fmt: skip
    for i in range(N_SECTIONS):
        text = f"Section number {i} says something."
        rows.append({"node_id": f"d#s{i:02d}", "node_type": "Section", "doc_id": "d", "parent_id": "d", "order": i,
                     "heading_path": ["Page", f"S{i}"], "text": text, "n_tokens": 30})  # fmt: skip
    return rows


class Server:
    """Call k (1-based) answers `no`; from call `fail_at` on it answers `mode`: garbage (parse error) or HTTP 400."""

    def __init__(self, fail_at: int | None = None, mode: str = "garbage"):
        self.fail_at, self.mode, self.calls = fail_at, mode, 0

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.calls += 1
        request = httpx.Request("POST", url)
        failing = self.fail_at is not None and self.calls >= self.fail_at
        if failing and self.mode == "http400":
            return httpx.Response(400, text="bad request", request=request)
        content = "not json" if failing else _no()
        return httpx.Response(200, json=chat_answer(content), request=request)

    def close(self) -> None:
        pass


def _no() -> str:
    return json.dumps({"depends": "no", "reason": "r", "evidence_a": "", "evidence_b": ""})


@pytest.fixture
def g3(make_config, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    cfg: Config = make_config(depends={"window": 5, "candidates_per_section": 3, "stop_check_calls": 4,
                                       "stop_max_rate": 0.25}, llm={"concurrency": 1})  # fmt: skip
    write_jsonl(cfg.layout.nodes, _nodes(), None, "node_id")

    def install(server: Server) -> Config:
        monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: server)
        return cfg

    return install


FINALS = ("edges_depends_within", "depends_within_judgements", "depends_within_unsure")


def _finals(cfg: Config) -> dict[str, bytes]:
    return {name: getattr(cfg.layout, name).read_bytes() for name in FINALS}


def test_partial_file_flushes_every_50_records_and_on_close(tmp_path):
    path = tmp_path / "p.jsonl"
    with PartialFile(path) as p:
        for i in range(49):
            p.add({"i": i})
        assert path.read_text(encoding="utf-8") == ""  # still in the write buffer
        p.add({"i": 49})
        assert len(path.read_text(encoding="utf-8").splitlines()) == 50
        p.add({"i": 50})
    assert [r["i"] for r in read_jsonl(path)] == list(range(51))


def test_a_finished_g3_removes_the_partial_file(g3):  # type: ignore[no-untyped-def]
    cfg = g3(Server())
    stats = run_g3(cfg)
    assert stats["directed_pairs_checked"] == 90
    assert not cfg.layout.depends_within_partial.exists()
    assert len(read_jsonl(cfg.layout.depends_within_judgements)) == 90


def test_a_stop_keeps_the_partial_file_and_the_previous_final_files(g3):  # type: ignore[no-untyped-def]
    cfg = g3(Server())
    run_g3(cfg)
    before = _finals(cfg)
    cfg.paths.cache.joinpath("llm.sqlite").unlink()  # ask again, now with a server that breaks after call 60
    cfg = g3(Server(fail_at=61))
    with pytest.raises(StopRuleError, match="whole run"):
        run_g3(cfg)
    rows = read_jsonl(cfg.layout.depends_within_partial)
    assert len(rows) == 90 and sum(r["outcome"] == "parse_error" for r in rows) == 30
    assert rows[0].keys() == read_jsonl(cfg.layout.depends_within_judgements)[0].keys()  # same record format
    assert _finals(cfg) == before


def test_a_crash_keeps_what_was_judged_and_the_previous_final_files(g3):  # type: ignore[no-untyped-def]
    cfg = g3(Server())
    run_g3(cfg)
    before = _finals(cfg)
    cfg.paths.cache.joinpath("llm.sqlite").unlink()
    cfg = g3(Server(fail_at=60, mode="http400"))
    with pytest.raises(LLMError, match="HTTP 400"):
        run_g3(cfg)
    assert len(read_jsonl(cfg.layout.depends_within_partial)) == 59  # every judgement before the failing call
    assert _finals(cfg) == before
    assert cfg.layout.running("g3").exists()  # G5 refuses the run until G3 finishes

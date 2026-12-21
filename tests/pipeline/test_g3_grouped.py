"""G3 with `depends.mode: grouped` end to end, against a fake server that answers grouped and per-pair prompts."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from conftest import chat_answer
from depgraph.clients import llm
from depgraph.core.config import Config
from depgraph.core.errors import StopRuleError
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.pipeline.g3_depends_within import run_g3

TEXTS = [
    "Zero: the reconciler keeps the replica count that the spec names.",
    "One: a replica count is the number of copies kept running at once.",
    "Two: set restartPolicy to OnFailure for every batch object you run.",
    "Three: restartPolicy decides when a stopped copy is started again.",
    "Four: gateways send traffic only to copies that report ready.",
]
IDS = [f"d#s{i}" for i in range(len(TEXTS))]
BY_TEXT = dict(zip(TEXTS, IDS, strict=True))
TEXT = dict(zip(IDS, TEXTS, strict=True))


def _nodes() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [{"node_id": "d", "node_type": "Document", "doc_id": "d", "heading_path": ["Page"],
                                   "text": "..."}]  # fmt: skip
    for i, nid in enumerate(IDS):
        rows.append({"node_id": nid, "node_type": "Section", "doc_id": "d", "parent_id": "d", "order": i,
                     "heading_path": ["Page", nid], "text": TEXT[nid], "n_tokens": 30})  # fmt: skip
    return rows


Rule = Callable[[str, str], str]  # (A, B) -> yes | no | unsure | badquote | omit | garbage


class Server:
    def __init__(self, grouped: Rule, pair: Rule):
        self.grouped, self.pair = grouped, pair
        self.bodies: list[dict[str, Any]] = []

    def post(self, url: str, json: dict[str, Any]) -> httpx.Response:  # noqa: A002 - mirrors httpx
        self.bodies.append(json)
        user = json["messages"][1]["content"]
        a = BY_TEXT[re.search(r"<<<A\n(.*?)\nA>>>", user, re.S).group(1)]  # type: ignore[union-attr]
        blocks = re.findall(r"<<<(B\d*)\n(.*?)\n\1>>>", user, re.S)
        if blocks[0][0] == "B":  # the per-pair prompt
            content = _dumps(_entry(None, a, BY_TEXT[blocks[0][1]], self.pair(a, BY_TEXT[blocks[0][1]])))
        else:
            verdicts = [(label, BY_TEXT[t], self.grouped(a, BY_TEXT[t])) for label, t in blocks]
            if any(v == "garbage" for _, _, v in verdicts):
                content = "not json"
            else:
                content = _dumps({"judgements": [_entry(lb, a, b, v) for lb, b, v in verdicts if v != "omit"]})
        return httpx.Response(200, json=chat_answer(content, prompt_tokens=90, completion_tokens=30),
                              request=httpx.Request("POST", url))  # fmt: skip

    def close(self) -> None:
        pass


def _entry(label: str | None, a: str, b: str, v: str) -> dict[str, Any]:
    ev_b = "not a quote from B at all" if v == "badquote" else TEXT[b][:25]
    out = {"depends": "yes" if v == "badquote" else v, "reason": "r", "evidence_a": TEXT[a][:25], "evidence_b": ev_b}
    return out if label is None else {"b": label, **out}


def _dumps(obj: Any) -> str:
    return json.dumps(obj)


GROUPED_RULE = {("d#s0", "d#s1"): "yes", ("d#s1", "d#s0"): "unsure", ("d#s2", "d#s3"): "badquote",
                ("d#s3", "d#s4"): "omit"}  # fmt: skip


@pytest.fixture
def setup(make_config, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    def make(mode: str = "grouped", **depends: Any) -> Callable[[Server], Config]:
        cfg: Config = make_config(depends={"window": 2, "candidates_per_section": 3, "stop_check_calls": 2,
                                           "stop_max_rate": 0.5, "mode": mode, **depends})  # fmt: skip
        write_jsonl(cfg.layout.nodes, _nodes(), None, "node_id")

        def install(server: Server) -> Config:
            monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: server)
            return cfg

        return install

    return make


def _grouped_server() -> Server:
    return Server(lambda a, b: GROUPED_RULE.get((a, b), "no"), lambda a, b: "yes")


def test_grouped_g3_asks_once_per_a_and_reasks_each_unclear_outcome_pair_by_pair(setup):  # type: ignore[no-untyped-def]
    server = _grouped_server()
    cfg = setup()(server)
    stats = run_g3(cfg)

    grouped_bodies = [b for b in server.bodies if "labelled" in b["messages"][1]["content"]]
    assert len(grouped_bodies) == 5 and len(server.bodies) == 8  # 5 sections A, then 3 re-asks
    assert {b["max_tokens"] for b in grouped_bodies} == {4096}  # depends.grouped_max_tokens
    assert {b["max_tokens"] for b in server.bodies if b not in grouped_bodies} == {256}  # llm.max_tokens, as before
    # window 2 over 5 sections: s0 and s4 have 2 neighbours, s1 and s3 have 3, s2 has 4
    assert stats["mode"] == "grouped" and stats["groups"] == 5 and stats["group_sizes"] == {"2": 2, "3": 2, "4": 1}
    assert stats["reasked"]["by_grouped_outcome"] == {"unsure": 1, "yes_evidence_missing": 1, "parse_error": 1}
    assert stats["reasked"]["pairs"] == 3 and stats["llm_calls_total"] == 8 and stats["calls"] == 8
    assert stats["prompt_tokens"] == 8 * 90 and stats["directed_pairs_checked"] == 14

    edges = {(e["source"], e["target"]): e for e in read_jsonl(cfg.layout.edges_depends_within)}
    assert set(edges) == {("d#s0", "d#s1"), ("d#s1", "d#s0"), ("d#s2", "d#s3"), ("d#s3", "d#s4")}
    assert edges[("d#s0", "d#s1")]["method"] == "window+grouped-counterfactual"
    assert edges[("d#s0", "d#s1")]["attrs"]["prompt"] == "depends_grouped"
    for pair in [("d#s1", "d#s0"), ("d#s2", "d#s3"), ("d#s3", "d#s4")]:  # re-asked: the per-pair judge's edge
        assert (edges[pair]["method"], edges[pair]["attrs"]["prompt"]) == (
            "window+counterfactual",
            "depends_counterfactual",
        )
    assert stats["edges_by_method"] == {"window+grouped-counterfactual": 1, "window+counterfactual": 3}

    rows = {r["pair_id"]: r for r in read_jsonl(cfg.layout.depends_within_judgements)}
    assert len(rows) == 14
    assert rows["d#s3=>d#s4"]["reasked"] is True and rows["d#s3=>d#s4"]["grouped_outcome"] == "parse_error"
    assert rows["d#s0=>d#s1"]["group_size"] == 2 and "reasked" not in rows["d#s0=>d#s1"]
    assert not cfg.layout.depends_within_partial.exists()

    again = setup()(Server(lambda a, b: pytest.fail("cached"), lambda a, b: pytest.fail("cached")))  # type: ignore[arg-type, return-value]
    assert run_g3(again)["cache_hits"] == 8  # resumes from the cache like pair mode


def test_grouped_output_files_have_the_schema_of_pair_mode(setup):  # type: ignore[no-untyped-def]
    per_pair = Server(lambda a, b: pytest.fail("per pair only"), lambda a, b: "unsure" if a == "d#s1" else "yes")  # type: ignore[arg-type, return-value]
    pair_cfg = setup("pair")(per_pair)
    run_g3(pair_cfg)
    lay = pair_cfg.layout
    files = (lay.edges_depends_within, lay.depends_within_judgements, lay.depends_within_unsure)
    pair_files = [read_jsonl(p) for p in files]
    run_g3(setup(grouped_reask=False)(_grouped_server()))
    grouped_files = [read_jsonl(p) for p in files]
    (pe, pj, pu), (ge, gj, gu) = pair_files, grouped_files
    assert {k for r in pe for k in r} == {k for r in ge for k in r}
    assert {k for r in pe for k in r["attrs"]} == {k for r in ge for k in r["attrs"]}
    assert {k for r in pj for k in r} <= {k for r in gj for k in r}  # grouped records only add fields
    assert {k for r in pu for k in r} <= {k for r in gu for k in r} and pu and gu


def test_without_reask_unclear_grouped_answers_stay_as_they_are(setup):  # type: ignore[no-untyped-def]
    server = _grouped_server()
    stats = run_g3(setup(grouped_reask=False)(server))
    assert len(server.bodies) == 5 and stats["reasked"]["pairs"] == 0
    assert stats["outcomes"] == {"edge": 1, "unsure": 1, "yes_evidence_missing": 1, "parse_error": 1, "no": 10}


def test_the_stop_rule_counts_judgements_and_stops_before_any_reask(setup):  # type: ignore[no-untyped-def]
    server = Server(lambda a, b: "garbage", lambda a, b: pytest.fail("no re-ask after a stop"))  # type: ignore[arg-type, return-value]
    cfg = setup()(server)
    with pytest.raises(StopRuleError) as e:
        run_g3(cfg)
    assert e.value.exit_code == 3 and len(server.bodies) == 2  # stop_check_calls grouped calls, one at a time
    stats = json.loads(cfg.layout.stats("g3_depends_within").read_text(encoding="utf-8"))
    assert stats["stop_rule"]["stopped"]["step"] == "grouped"
    # the first two grouped calls hold 2 + 3 B sections; each B of an answer that is not JSON is a parse error
    assert stats["stop_rule"]["stopped"]["parse_error"] == 5 and stats["stop_rule"]["stopped"]["calls"] == 5
    assert stats["stop_rule"]["checked_after"] == 2 and stats["stop_rule"]["grouped_calls_failed_whole"] == 2
    assert cfg.layout.depends_within_partial.exists() and not cfg.layout.edges_depends_within.exists()


def test_one_bad_b_in_every_grouped_call_does_not_stop_the_run(setup):  # type: ignore[no-untyped-def]
    """Every call leaves out its first B (a parse error for that B): 5 of 14 judgements, 0.357, under the limit of
    0.4, although every grouped call has one. The re-ask then repairs those five."""

    def first_b_left_out(a: str, b: str) -> str:
        i = IDS.index(a)
        return "omit" if b == next(x for x in IDS if x != a and abs(IDS.index(x) - i) <= 2) else "no"

    server = Server(first_b_left_out, lambda a, b: "no")
    stats = run_g3(setup(stop_check_calls=3, stop_max_rate=0.4)(server))
    rule = stats["stop_rule"]
    assert rule["stopped"] is None and rule["grouped_calls_failed_whole"] == 0
    assert rule["first_calls"]["calls"] == 9 and rule["first_calls"]["parse_error"] == 3  # 2 + 3 + 4 B sections
    assert rule["all_calls"]["parse_error_rate"] == round(5 / 14, 4)
    assert stats["reasked"]["by_grouped_outcome"] == {"parse_error": 5} and stats["outcomes"] == {"no": 14}

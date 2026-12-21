"""`depgraph depends-compare`: statistics, seeded balanced selection, the report on a hand-checked example, and a dry
run that sends nothing."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pytest

from conftest import REPO  # noqa: F401 - conftest fixtures
from depgraph.clients import llm
from depgraph.core.config import Config
from depgraph.core.files import read_jsonl, write_jsonl
from depgraph.pipeline.cli import main as depgraph_main
from depgraph.pipeline.common import load_nodes
from depgraph.pipeline.depends_compare import cohen_kappa, run_compare, select, wilson
from pipeline.test_g3_grouped import IDS, TEXT, Server, _nodes

PER_PAIR_EDGES = {("d#s0", "d#s1"), ("d#s2", "d#s3")}
GROUPED_YES = {("d#s0", "d#s1"), ("d#s1", "d#s0")}  # recovers one per-pair edge and adds one


def _judgements(cfg: Config, missing: set[tuple[str, str]] = frozenset()) -> Any:  # type: ignore[assignment]
    """A per-pair judgements file for window 2 over the five sections; s4 -> s3 left out, so s4 is not eligible."""
    rows = []
    for i, a in enumerate(IDS):
        for b in IDS[max(0, i - 2) : i + 3]:
            if b == a or (a, b) in missing:
                continue
            edge = (a, b) in PER_PAIR_EDGES
            rows.append({"pair_id": f"{a}=>{b}", "source": a, "target": b, "outcome": "edge" if edge else "no",
                         "reason": "r", "evidence_a": "", "evidence_b": "", "completion_tokens": 40})  # fmt: skip
    path = cfg.out_dir / "per_pair.jsonl"
    write_jsonl(path, rows, None, "pair_id")
    return path


@pytest.fixture
def cfg(make_config) -> Config:  # type: ignore[no-untyped-def]
    c: Config = make_config(depends={"window": 2, "candidates_per_section": 3})
    write_jsonl(c.layout.nodes, _nodes(), None, "node_id")
    return c


# ---------------------------------------------------------------- statistics


def test_cohen_kappa_and_wilson_on_hand_values():
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "b", "b", "b"]) == 0.5  # po 0.75, pe 0.5
    assert cohen_kappa(["x", "x"], ["x", "x"]) == 1.0 and cohen_kappa([], []) is None
    assert wilson(0, 0) is None
    lo, hi = wilson(10, 10)  # type: ignore[misc]
    assert hi == 1.0 and 0.72 < lo < 0.73
    lo, hi = wilson(1, 2)  # type: ignore[misc]
    assert lo < 0.5 < hi


# ---------------------------------------------------------------- selection


def test_selection_is_seeded_balanced_and_needs_every_pair_judged(cfg: Config):
    per_pair = {r["pair_id"]: r for r in read_jsonl(_judgements(cfg, missing={("d#s4", "d#s3")}))}
    nodes = load_nodes(cfg)
    sample, info = select(cfg, nodes, per_pair, 1, seed=5)
    assert info == {"eligible_with_edge": 2, "eligible_without_edge": 2, "sampled_with_edge": 1,
                    "sampled_without_edge": 1}  # fmt: skip  # s4 lacks a judged pair
    assert select(cfg, nodes, per_pair, 1, seed=5)[0] == sample
    a_with, a_without = list(sample)
    assert a_with in ("d#s0", "d#s2") and a_without in ("d#s1", "d#s3")
    seen = {tuple(select(cfg, nodes, per_pair, 1, seed=s)[0]) for s in range(20)}
    assert len(seen) > 1  # the seed decides
    assert sample[a_with] == [b for b in IDS if b != a_with and abs(IDS.index(b) - IDS.index(a_with)) <= 2]


# ---------------------------------------------------------------- report


def _a_and_bs(user: str) -> tuple[str, tuple[str, ...]]:
    """Section A of a grouped prompt and its B sections in the order the prompt lists them."""
    a = next(x for x in IDS if f"<<<A\n{TEXT[x]}\nA>>>" in user)
    return a, tuple(x for _, x in sorted((user.index(TEXT[x]), x) for x in IDS if x != a and TEXT[x] in user))


def test_report_on_a_hand_checked_example(cfg: Config, monkeypatch: pytest.MonkeyPatch):
    path = _judgements(cfg, missing={("d#s4", "d#s3")})
    server = Server(lambda a, b: "yes" if (a, b) in GROUPED_YES else "no", lambda a, b: pytest.fail("no re-ask"))  # type: ignore[arg-type, return-value]
    monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: server)
    rep = run_compare(cfg, path, per_half=2, seed=1)

    assert len(server.bodies) == 8 and {b["max_tokens"] for b in server.bodies} == {8192}  # 4 groups, two orders
    # requests arrive from llm.concurrency threads in any order: compare them as a multiset of (A, B sections in order)
    sent = Counter(_a_and_bs(b["messages"][1]["content"]) for b in server.bodies)
    groups = {(a, tuple(sorted(bs, key=IDS.index))) for a, bs in sent}
    assert len(groups) == 4 and all(len(bs) > 1 for _, bs in groups)
    assert all(sent[(a, bs)] == 1 and sent[(a, bs[::-1])] == 1 for a, bs in groups)  # document order and reversed
    for order in ("document", "reversed"):
        o = rep["orders"][order]
        assert (o["pairs"], o["per_pair_edges"], o["recovered"], o["extra_edges"]) == (12, 2, 1, 1)
        assert o["recovered_rate"] == 0.5 and o["recovered_rate_95ci"] == wilson(1, 2)
        assert o["kappa_with_per_pair"] == 0.4  # po 10/12, pe 104/144
        assert o["calls_truncated"] == 0 and o["usage"]["calls"] == 4
        assert sum(v["pairs"] for v in o["by_group_size"].values()) == 12
        assert set(o["by_position"]) == {"b_before_a", "b_after_a"}
    assert rep["kappa_between_orders"] == 1.0
    assert rep["pass"]["recovered_rate >= 0.95 in both orders"]["holds"] is False and rep["passed"] is False
    assert rep["pass"]["no answer cut at max_tokens"]["holds"] is True

    out = cfg.layout.depends_compare
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["passed"] is False
    rows = read_jsonl(out / "disagreements.jsonl")
    assert [r["pair_id"] for r in rows] == ["d#s1=>d#s0", "d#s2=>d#s3"]
    assert rows[1]["per_pair"]["outcome"] == "edge" and rows[1]["document"]["outcome"] == "no"


# ---------------------------------------------------------------- dry run


def test_dry_run_plans_and_sends_nothing(cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys):
    path = _judgements(cfg, missing={("d#s4", "d#s3")})

    def no_client(*a: Any, **k: Any) -> Any:
        raise AssertionError("a dry run must not open an LLM client")

    monkeypatch.setattr(llm, "LLMClient", no_client)
    monkeypatch.setattr("depgraph.pipeline.depends_compare.LLMClient", no_client)
    args = ["--config", str(cfg.config_file), "depends-compare", "--judgements", str(path), "--sample", "2"]
    args.append("--dry-run")
    assert depgraph_main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["dry_run"] is True and plan["calls"] == 8 and plan["pairs_judged_per_order"] == 12
    assert plan["prompt_tokens_estimate"] > 8 * 30 and plan["answer_tokens_estimate"] == 2 * 12 * 40
    assert plan["answer_token_budget"] == 8 * 8192 and plan["minutes_at_max_requests_per_minute"] is None
    assert plan["calls_answer_over_budget_estimate"] == 0  # at most 4 B x 40 tokens
    assert not cfg.paths.cache.exists() and not cfg.layout.depends_compare.exists()  # no cache opened, nothing written


def test_missing_judgements_file_is_a_clear_stop(cfg: Config, capsys):
    assert depgraph_main(["--config", str(cfg.config_file), "depends-compare", "--judgements", "nope.jsonl"]) == 2
    assert "not found" in capsys.readouterr().err


def test_dry_run_counts_calls_whose_estimated_answer_exceeds_the_budget(cfg: Config):
    """Groups of 2, 3, 4 and 3 B sections, in two orders; 40 tokens per B: over 100 are the groups of 3 and 4."""
    path = _judgements(cfg, missing={("d#s4", "d#s3")})
    small = cfg.model_copy(update={"depends": cfg.depends.model_copy(update={"grouped_max_tokens": 100})})
    plan = run_compare(small, path, per_half=2, seed=1, dry_run=True)
    assert plan["calls"] == 8 and plan["calls_answer_over_budget_estimate"] == 6

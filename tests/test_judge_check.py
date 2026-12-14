"""experiments/judge_check.py: gold loading, scoring, repeats with other seeds, the batch sheet. No LLM server."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import judge_check as jc

ROWS = [  # pair_id, label, A text, B text
    ("mc-01", "yes", "Set restartPolicy to Always.", "restartPolicy can be Always, OnFailure or Never."),
    ("mc-02", "no", "Pods run containers.", "Labels are key value pairs."),
    ("mc-03", "unsure", "x", "y"),
]


def write_gold(gold: Path) -> None:
    gold.mkdir()
    with (gold / "sheet.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, jc.COLUMNS)
        w.writeheader()
        for pid, label, a, b in ROWS:
            w.writerow(
                {
                    "pair_id": pid,
                    "a_page": "Pod Lifecycle",
                    "a_heading": "Pod Lifecycle > Restart",
                    "a_text": a,
                    "b_page": "Pods",
                    "b_heading": "Pods",
                    "b_text": b,
                    "question": "q",
                    "label": label,
                    "note": "",
                }
            )
    pairs = [{"pair_id": p, "group": "g3_window", "batch": 1, "source": f"s{p}", "target": f"t{p}"} for p, *_ in ROWS]
    pairs[0]["matched_term"] = "restartPolicy"
    (gold / "pairs.jsonl").write_text("".join(json.dumps(p) + "\n" for p in pairs), encoding="utf-8")


class FakeClient:
    """Answers yes with real quotes for mc-01's texts, no otherwise; with seed+1 it flips mc-02 to yes."""

    calls: list[dict[str, Any]] = []
    base = 0

    def __init__(self, cfg):
        self.seed = cfg.seed

    def call(self, prompt, **f):
        from depgraph.shared.llm import CallResult

        FakeClient.calls.append({"seed": self.seed, **f})
        yes = "restartPolicy" in f["text_a"] or (self.seed == FakeClient.base + 1 and "Pods run" in f["text_a"])
        ans = {
            "depends": "yes" if yes else "no",
            "reason": "r",
            "evidence_a": f["text_a"],
            "evidence_b": f["text_b"],
        }
        return CallResult("k", ans, "raw", None, 1, 1, 0.5, "stop", cache_hit=False)

    def close(self):
        pass


def test_run_scores_labelled_pairs_and_counts_unstable(cfg, tmp_path, monkeypatch, capsys):
    write_gold(tmp_path / "gold")
    monkeypatch.setattr(jc, "load_config", lambda _p: cfg)
    monkeypatch.setattr(jc, "LLMClient", FakeClient)
    FakeClient.calls, FakeClient.base = [], cfg.seed
    out = tmp_path / "out"
    jc.main(["--gold", str(tmp_path / "gold"), "run", "--config", "x", "--temperature", "0", "--out", str(out)])
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert (s["pairs"], s["gold_yes"], s["tp"], s["fp"], s["fn"]) == (2, 1, 1, 0, 0)  # the unsure row is left out
    assert s["precision"] == 1.0 and s["unstable"] == 1 and s["temperature"] == 0
    assert s["pass"] is False  # precision 1/1 is not enough judged yes to pass
    assert s["precision_ci95"] == jc.wilson(1, 1)
    assert {c["seed"] for c in FakeClient.calls} == {cfg.seed, cfg.seed + 1}
    first = FakeClient.calls[0]
    assert first["heading_a"] == "Pod Lifecycle > Restart" and first["title_a"] == "Pod Lifecycle"
    assert "restartPolicy" in first["matched_term_block"]  # the G4 term reaches the prompt as in the pipeline
    assert len((out / "judgements.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    assert s["prompt"].startswith("depends_counterfactual_v1@")


def test_later_prompts_fill_like_v1(cfg):
    from depgraph.shared.llm import load_prompt

    fields = {k: "x" for k in ("title_a", "heading_a", "text_a", "title_b", "heading_b", "text_b")}
    v1, v2, v3 = (load_prompt(cfg.paths.prompts, f"depends_counterfactual_v{n}") for n in (1, 2, 3))
    for p in (v1, v2, v3):  # judge() passes the same fields to every version
        assert "<<<A\nx\nA>>>" in p.user.substitute(**fields, matched_term_block="")
    assert "would they miss a definition" in v2.user.template and v1.version != v2.version
    assert "does not itself state the detail" in v3.user.template


def test_sheet_writes_next_batch_without_known_pairs(cfg, tmp_path, monkeypatch):
    gold = tmp_path / "gold"
    write_gold(gold)
    secs = {
        f"d{d}.md#{i}": {
            "node_id": f"d{d}.md#{i}",
            "node_type": "Section",
            "doc_id": f"d{d}.md",
            "order": i,
            "parent_id": f"d{d}.md",
            "heading_path": [f"D{d}", str(i)],
            "text": f"text {d}{i}",
            "n_tokens": 50,
        }
        for d in (1, 2)
        for i in range(3)
    }
    docs = {
        f"d{d}.md": {"node_id": f"d{d}.md", "node_type": "Document", "doc_id": f"d{d}.md", "heading_path": [f"D{d}"]}
        for d in (1, 2)
    }
    monkeypatch.setattr(jc, "load_config", lambda _p: cfg)
    monkeypatch.setattr(jc, "load_nodes", lambda _c: {**docs, **secs})
    ref = {"edge_type": "REFERENCES", "cross_document": True, "source": "d1.md#0", "target": "d2.md#1"}
    cfg.layout.edges_structural.parent.mkdir(parents=True, exist_ok=True)
    cfg.layout.edges_structural.write_text(json.dumps(ref) + "\n", encoding="utf-8")
    jc.main(["--gold", str(gold), "sheet", "--config", "x", "--n", "4"])
    pairs = [json.loads(x) for x in (gold / "pairs.jsonl").read_text(encoding="utf-8").splitlines()]
    new = [p for p in pairs if p["batch"] == 2]
    assert [p["pair_id"] for p in new] == sorted(p["pair_id"] for p in new) and new[0]["pair_id"] == "mc-04"
    assert sorted(p["group"] for p in new) == ["g3_window", "g3_window", "references"]  # only 1 REFERENCES pair
    with (gold / "batch2_sheet.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 3 and all(r["label"] == "" for r in rows) and "group" not in rows[0]


def test_wilson_interval():
    assert jc.wilson(2, 2) == [0.342, 1.0]  # the flash-next run: 2 judged yes, both right
    assert jc.wilson(8, 10) == [0.49, 0.943]
    assert jc.wilson(0, 0) is None

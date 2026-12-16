"""DEPENDS gold set, part A: judge every pair once with prompts v1 and v3, then score them against the locked gold.csv.

    PYTHONPATH=src python docs/qa/depends_gold/evaluate.py CACHE_DIR

Reads private/round1/gold.csv and writes judgements.json and scores.json beside it. The LLM is asked only while
judgements.json is missing: the first round is the result, never a later one. CACHE_DIR must be outside the repository;
it lets a stopped round go on without asking a pair twice."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from depgraph.core.config import load_config
from depgraph.shared.depends import judge
from depgraph.shared.llm import LLMClient, load_prompt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ROUND = HERE / "private" / "round1"
PROMPTS = {"v1": "depends_counterfactual_v1", "v3": "depends_counterfactual_v3"}
DRAWS, SEED = 10_000, 20261216


def lock(gold: Path) -> None:
    """Fix gold.csv before the first answer of a prompt exists; stop if it changed since."""
    now = {"gold_sha256": hashlib.sha256(gold.read_bytes()).hexdigest()}
    path = ROUND / "gold_lock.json"
    if not path.exists():
        if (ROUND / "judgements.json").exists():
            sys.exit("judgements.json is older than the lock")
        path.write_text(json.dumps(now) + "\n", encoding="utf-8")
    elif json.loads(path.read_text(encoding="utf-8")) != now:
        sys.exit("gold.csv is not the locked one")


def ask(rows: list[dict], cache: Path) -> list[dict]:
    cache = cache.resolve()
    if cache.is_relative_to(REPO):
        sys.exit("CACHE_DIR must be outside the repository")
    lines = (REPO / "output" / "exp-impact-01" / "nodes.jsonl").read_text(encoding="utf-8").splitlines()
    nodes = {n["node_id"]: n for n in map(json.loads, lines)}
    cfg = load_config(REPO / "config" / "data.yaml")
    cfg = cfg.model_copy(update={"paths": cfg.paths.model_copy(update={"cache": cache})})
    out = []
    with LLMClient(cfg) as client:
        for name, version in PROMPTS.items():
            prompt = load_prompt(cfg.paths.prompts, version)
            used = {"prompt": name, "model": cfg.llm.model, "temperature": cfg.llm.temperature, "seed": cfg.seed}
            for k, r in enumerate(rows, 1):
                out.append(
                    {"item": r["item"], **used, **judge(client, prompt, nodes, r["source"], r["target"]).record()}
                )
                if k % 25 == 0:
                    print(name, k, flush=True)
    return out


def rates(y: np.ndarray, p: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Precision and recall for each row of weights; nan where nothing was predicted or nothing is there to find."""
    hit, said, real = w @ (y & p), w @ p, w @ y
    with np.errstate(invalid="ignore", divide="ignore"):
        return hit / said, hit / real


def score(rows: list[dict], said: dict[str, dict[str, bool]], weighted: bool) -> dict:
    """v1, v3 and v3 - v1, with 95% intervals from resampling pages; every prompt sees the same draws."""
    y = np.array([r["label"] == "yes" for r in rows])
    w = np.array([float(r["weight"]) if weighted else 1.0 for r in rows])
    pages, at = np.unique([r["page"] for r in rows], return_inverse=True)
    times = np.random.default_rng(SEED).multinomial(len(pages), np.full(len(pages), 1 / len(pages)), DRAWS)[:, at]
    out: dict = {"pairs": len(rows), "gold_yes": int(y.sum())}
    kept = {}
    for name in PROMPTS:
        p = np.array([said[name][r["item"]] for r in rows])
        point, boot = rates(y, p, w[None, :]), rates(y, p, times * w)
        kept[name] = point, boot
        out[name] = {"said_yes": int(p.sum()), "right": int((y & p).sum())}
        out[name] |= {m: interval(a[0], b) for m, a, b in zip(("precision", "recall"), point, boot, strict=True)}
    out["v3-v1"] = {
        m: interval(kept["v3"][0][i][0] - kept["v1"][0][i][0], kept["v3"][1][i] - kept["v1"][1][i])
        for i, m in enumerate(("precision", "recall"))
    }
    return out


def interval(point: float, boot: np.ndarray) -> dict:
    ok = boot[~np.isnan(boot)]
    low, high = np.percentile(ok, [2.5, 97.5]) if len(ok) else (np.nan, np.nan)
    vals = {k: None if np.isnan(v) else round(float(v), 3) for k, v in (("value", point), ("low", low), ("high", high))}
    return {**vals, "undefined_draws": DRAWS - len(ok)}


def main(cache: Path) -> None:
    gold = ROUND / "gold.csv"
    lock(gold)
    with gold.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    done = ROUND / "judgements.json"
    if not done.exists():
        done.write_text(json.dumps(ask(rows, cache), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    js = json.loads(done.read_text(encoding="utf-8"))
    said = {n: {j["item"]: j["outcome"] == "edge" for j in js if j["prompt"] == n} for n in PROMPTS}
    assert all(set(s) == {r["item"] for r in rows} for s in said.values())
    rows = [r for r in rows if r["label"] != "unsure"]
    result: dict = {"outcomes": {n: dict(Counter(j["outcome"] for j in js if j["prompt"] == n)) for n in PROMPTS}}
    same = [r for r in rows if len(set(r["votes"].split("|"))) == 1]
    for title, part in (("all", rows), ("unanimous", same)):
        for s in ("within", "linked"):
            chosen = [r for r in part if r["stratum"] == s]
            result[f"{title}/{s}/weighted"] = score(chosen, said, True)
            result[f"{title}/{s}/unweighted"] = score(chosen, said, False)
        result[f"{title}/both/unweighted"] = score(part, said, False)
    (ROUND / "scores.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    # 3 pairs, weights 1, 2, 3: said yes to the first two, the first and the third are yes
    check = rates(np.array([True, False, True]), np.array([True, True, False]), np.array([[1.0, 2.0, 3.0]]))
    assert np.allclose([c[0] for c in check], [1 / 3, 1 / 4])
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))

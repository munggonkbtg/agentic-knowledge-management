"""AI-03, second round: judge the 14 pairs once with prompt v3, then fill the blind form.

    PYTHONPATH=src python docs/qa/upload_decisions/ai03/v3/build.py CACHE_DIR

Writes judgements.json (all 14 outcomes), key.csv (item -> prompt, for the coordinator only) and the data block of
review.html. The LLM is asked only while judgements.json is missing: the first round is the result, never a later one.
CACHE_DIR must be outside the repository; it lets a stopped round go on without asking a pair twice."""

from __future__ import annotations

import csv
import json
import random
import re
import sys
from pathlib import Path

from depgraph.core.config import load_config
from depgraph.shared.depends import judge
from depgraph.shared.llm import LLMClient, load_prompt

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
RUN = REPO / "output" / "dev-pods-01"
PROMPT = "depends_counterfactual_v3"
SHUFFLE_SEED = 20261216


def jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def run_v3(sheet: list[dict], cache: Path) -> list[dict]:
    cache = cache.resolve()
    if cache.is_relative_to(REPO):
        sys.exit("CACHE_DIR must be outside the repository")
    nodes = {n["node_id"]: n for n in jsonl(RUN / "nodes.jsonl")}
    found = jsonl(RUN / "edges_depends_within.jsonl") + jsonl(RUN / "edges_depends_cross.jsonl")
    edges = {(e["source"], e["target"]): e for e in found}
    cfg = load_config(REPO / "config" / "data.yaml")
    cfg = cfg.model_copy(update={"paths": cfg.paths.model_copy(update={"cache": cache})})
    prompt = load_prompt(cfg.paths.prompts, PROMPT)
    settings = {"prompt": prompt.version, "model": cfg.llm.model, "temperature": cfg.llm.temperature, "seed": cfg.seed}
    out = []
    with LLMClient(cfg) as client:
        for r in sheet:
            a, b = r["section_a"], r["section_b"]
            j = judge(client, prompt, nodes, a, b, edges[a, b]["attrs"].get("matched_term"))
            out.append({"row": r["row"], **j.record(), **settings})
    return out


def main(cache: Path) -> None:
    with open(HERE.parent.parent / "ai03_sheet.csv", encoding="utf-8-sig", newline="") as f:
        sheet = list(csv.DictReader(f))
    done = HERE / "judgements.json"
    if not done.exists():
        rows = run_v3(sheet, cache)
        done.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    v3 = {j["row"]: j for j in json.loads(done.read_text(encoding="utf-8"))}

    items = []
    for r in sheet:
        shown = {k: r[k] for k in ("section_a", "section_b", "text_a", "text_b")}
        items.append(("v1", r["row"], {**shown, **{k: r[k] for k in ("quote_a", "quote_b", "reason")}}))
        j = v3[r["row"]]
        if j["outcome"] == "edge":
            quotes = {"quote_a": j["evidence_a"], "quote_b": j["evidence_b"], "reason": j["reason"]}
            items.append(("v3", r["row"], {**shown, **quotes}))
    random.Random(SHUFFLE_SEED).shuffle(items)

    with open(HERE / "key.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "prompt", "row"])
        w.writerows([i, prompt, row] for i, (prompt, row, _) in enumerate(items, 1))
    data = json.dumps([{"item": str(i), **d} for i, (_, _, d) in enumerate(items, 1)], ensure_ascii=False)
    data = data.replace("<", "\\u003c")  # a "</script>" in a page must not end the block
    form = HERE / "review.html"
    html, n = re.subn(r'(<script type="application/json" id="data">).*?(</script>)', lambda m: m[1] + data + m[2],
                      form.read_text(encoding="utf-8"), flags=re.DOTALL)  # fmt: skip
    assert n == 1, "review.html has no data block"
    form.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))

"""Edges made without any LLM call, for the no-LLM experiments (`run_impact.py --extra-edges`).

- COCHANGE (document level): two pages of the T0 knowledge base that were edited in the same commit, at least
  `--min-count` times, in the history BEFORE T0 (the ancestors of the T0 commit), so nothing after T0 can leak into
  the labels. Merge commits and commits touching more than `--max-files` pages are left out (bulk edits say little).
  weight = commits together / commits of the page with fewer. Renames are not followed: a page's history before
  it got its T0 path is lost.
- TERM (section level, across documents only): two sections of different pages that share a rare specific term.
  Terms come from rules: text in backticks, flags (`--x`), CamelCase names, dotted or slashed keys. A term counts
  when it is in 2 to `--df-max` pages. Each section keeps its `--top-k` strongest neighbours (sum of the shared terms'
  idf), as RELATED keeps its top 5. This stands where G4's LLM def-use extraction stands in the full pipeline.

    python experiments/impact/nollm_edges.py cochange --repo <kubernetes/website clone> --t0 <sha> \
        --docs <dataset>/docs --out experiments/impact/edges_nollm/cochange_min2.jsonl
    python experiments/impact/nollm_edges.py term --config config/exp_impact.yaml \
        --out experiments/impact/edges_nollm/term_df10.jsonl
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import combinations
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # experiments/

_TERM = re.compile(
    r"`([^`\n]{2,60})`"  # code span
    r"|(?<![\w-])(--[a-z][a-z0-9-]+)"  # flag
    r"|\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)\b"  # CamelCase
    r"|\b([a-z][\w-]*(?:[./][\w-]+)+)\b"  # dotted or slashed key
)


def terms_of(text: str) -> set[str]:
    """Specific terms of a text, lowercased; a code span counts whole (inner spaces collapsed)."""
    out = set()
    for m in _TERM.finditer(text):
        term = " ".join(next(g for g in m.groups() if g).split()).casefold()
        if len(term) >= 3 and not term.isdigit():
            out.add(term)
    return out


def term_edges(text: dict[str, str], doc_of: dict[str, str], df_max: int, top_k: int) -> list[dict[str, Any]]:
    has = {s: terms_of(t) for s, t in text.items()}
    docs_with: dict[str, set[str]] = defaultdict(set)
    secs_with: dict[str, list[str]] = defaultdict(list)
    for s in sorted(has):
        for t in has[s]:
            docs_with[t].add(doc_of[s])
            secs_with[t].append(s)
    n_docs = len(set(doc_of.values()))
    idf = {t: math.log(n_docs / len(d)) for t, d in docs_with.items() if 2 <= len(d) <= df_max}
    score: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for t, w in idf.items():
        for a, b in combinations(secs_with[t], 2):
            if doc_of[a] != doc_of[b]:
                score[a][b] += w
                score[b][a] += w
    best: dict[tuple[str, str], float] = {}
    for a in sorted(score):
        for b, w in sorted(score[a].items(), key=lambda x: (-x[1], x[0]))[:top_k]:
            best[(min(a, b), max(a, b))] = w
    return [
        {"edge_type": "TERM", "source": a, "target": b, "weight": round(w, 4)} for (a, b), w in sorted(best.items())
    ]


def cochange_edges(
    commits: Iterable[list[str]], pages: set[str], min_count: int, max_files: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """`commits`: the pages each commit touched. Returns the edges and what was counted."""
    alone: Counter[str] = Counter()
    together: Counter[tuple[str, str]] = Counter()
    seen: Counter[str] = Counter()
    for files in commits:
        mine = sorted(set(files) & pages)
        seen["commits touching a T0 page"] += bool(mine)
        if not mine or len(set(files)) > max_files:
            seen["left out: more than max_files pages"] += bool(mine)
            continue
        alone.update(mine)
        together.update(combinations(mine, 2))
    edges = [
        {"edge_type": "COCHANGE", "source": a, "target": b, "count": n, "weight": round(n / min(alone[a], alone[b]), 4)}
        for (a, b), n in sorted(together.items())
        if n >= min_count
    ]
    return edges, {**seen, "page pairs seen together": len(together), "edges": len(edges)}


def read_commits(repo: Path, t0: str, prefix: str) -> list[list[str]]:
    """Pages under `prefix` touched by each non-merge ancestor of `t0` (the T0 commit itself included)."""
    if not re.fullmatch(r"[0-9a-f]{40}", t0):
        raise SystemExit("--t0 must be a full commit sha")
    log = subprocess.run(  # noqa: S603 (fixed git command, sha checked above)
        ["git", "-C", str(repo), "log", "--no-merges", "--format=@%H", "--name-only", t0, "--", prefix],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    out: list[list[str]] = []
    for line in log.splitlines():
        if line.startswith("@"):
            out.append([])
        elif line.strip():
            out[-1].append(line.strip())
    return out


def write(path: Path, edges: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in edges), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="nollm_edges")
    sub = ap.add_subparsers(dest="command", required=True)
    co = sub.add_parser("cochange")
    co.add_argument("--repo", type=Path, required=True)
    co.add_argument("--t0", required=True, help="the T0 commit: only its ancestors are read")
    co.add_argument("--docs", type=Path, required=True, help="the dataset's docs/ folder (the T0 pages)")
    co.add_argument("--id-prefix", default="content/en/docs/")
    co.add_argument("--min-count", type=int, default=2)
    co.add_argument("--max-files", type=int, default=10)
    co.add_argument("--out", type=Path, required=True)
    te = sub.add_parser("term")
    te.add_argument("--config", type=Path, required=True, help="base run config: its corpus gives the sections")
    te.add_argument("--df-max", type=int, default=10)
    te.add_argument("--top-k", type=int, default=5)
    te.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.command == "cochange":
        pages = {a.id_prefix + p.relative_to(a.docs).as_posix() for p in a.docs.rglob("*.md")}
        edges, info = cochange_edges(read_commits(a.repo, a.t0, a.id_prefix), pages, a.min_count, a.max_files)
        info["pages with an edge"] = len({d for e in edges for d in (e["source"], e["target"])})
    else:
        from depgraph.core.config import load_config
        from impact.harness import KnowledgeBase

        kb = KnowledgeBase.load(load_config(a.config).layout.corpus)
        edges = term_edges(kb.text, kb.doc_of, a.df_max, a.top_k)
        info = {
            "edges": len(edges),
            "sections with an edge": len({s for e in edges for s in (e["source"], e["target"])}),
        }
    write(a.out, edges)
    print(json.dumps({"out": str(a.out), **info}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""MENTIONS phase 1 (docs/references_design.md section 13): unlinked mentions of a page's name, measured, outside src/.

Reads a finished G1 run (nodes.jsonl, edges_structural.jsonl, corpus/) and writes only under --out.

    # edges, a tau sweep and recall on the RQ1 masks (a run built with dataset.holdout, e.g. dev-concepts-01)
    uv run python experiments/mentions.py run --run output/dev-concepts-01 \
        --masks ../kms-dataset/kubernetes/eval/rq1/link_masks.jsonl --tau 0.02 --out experiments/results/mentions/<date>
    # 50 MENTIONS-only pairs for people to label (written to <out>/sheet.csv)
    uv run python experiments/mentions.py sheet --out experiments/results/mentions/<date> --n 50
    # precision of the labelled sheet
    uv run python experiments/mentions.py score --out experiments/results/mentions/<date>

Aliases of a page: front matter `title`, `linktitle` and the file name (not `_index` / `index`). Hugo `aliases` are
redirect URLs, not names, so they are not used. link_prob(alias, page) = links whose anchor text is the alias and
that point at the page / every occurrence of the alias (as anchor text or plain text), from the run's own links;
masked links and their siblings (G1 removes both from the text) are left out, so the hold-out does not leak into
the probability. Labels come from people only.
"""

from __future__ import annotations

import argparse
import csv
import json
import posixpath
import random
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from depgraph.g1_structural import masked_sibling_edge_ids
from judge_check import read_jsonl, wilson

METHOD = "mention-v1"
TAUS = (0.0, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2)
SHEET_COLUMNS = [
    "pair_id",
    "a_page",
    "a_heading",
    "a_snippet",
    "alias",
    "b_page",
    "question",
    "label",
    "note",
    "source",
    "target",
]
QUESTION = "Does the text of A refer to page B (the page itself, not only the common word)?"
CODE_RE = re.compile(r"^(```|~~~).*?^\1[^\n]*$|`[^`\n]+`", re.M | re.S)
# linked text is a REFERENCES, not a mention
LINK_RE = re.compile(r"!?\[[^\]]*\]\([^)]*\)|<a\s[^>]*>.*?</a>", re.I | re.S)
HEADING_RE = re.compile(r"^#{1,6} .*$", re.M)  # shortcut: headings are skipped, measure them if recall is short
TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    """Lowercase word tokens, a final `s` dropped from words longer than 3 letters (Pods = Pod).

    shortcut: English plural only, add rules when the corpus has other languages."""
    out = []
    for t in TOKEN_RE.findall(unicodedata.normalize("NFC", text).lower()):
        out.append(t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t)
    return out


def norm(text: str) -> str:
    return " ".join(tokens(text))


def alias_index(docs: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """alias -> {doc_id: alias_source}; the first source wins for a page (title before linktitle before filename)."""
    idx: dict[str, dict[str, str]] = defaultdict(dict)
    for d in docs:
        fm = d.get("front_matter") or {}
        stem = posixpath.splitext(posixpath.basename(d["doc_id"]))[0]
        cands = [("title", d.get("title")), ("linktitle", fm.get("linktitle"))]
        if stem not in ("_index", "index"):
            cands.append(("filename", stem.replace("-", " ").replace("_", " ")))
        for src, text in cands:
            a = norm(str(text or ""))
            if a:
                idx[a].setdefault(d["doc_id"], src)
    return dict(idx)


def plain_text(text: str) -> str:
    """Section text without code, links and headings: what is left can only hold unlinked mentions."""
    return HEADING_RE.sub(" ", LINK_RE.sub(" ", CODE_RE.sub(" ", text)))


def find_aliases(toks: list[str], aliases: dict[str, Any], max_len: int) -> list[str]:
    """Aliases in a token list, longest first at each position, matches never overlap."""
    out, i = [], 0
    while i < len(toks):
        for n in range(min(max_len, len(toks) - i), 0, -1):
            a = " ".join(toks[i : i + n])
            if a in aliases:
                out.append(a)
                i += n
                break
        else:
            i += 1
    return out


def pick_target(cands: dict[str, str], src_doc: str) -> str | None:
    """The one page an alias names from `src_doc`: the only candidate, or the only one whose folder holds the source."""
    if len(cands) == 1:
        return next(iter(cands))
    here = posixpath.dirname(src_doc) + "/"
    near = [d for d in cands if here.startswith(posixpath.dirname(d) + "/")]
    return near[0] if len(near) == 1 else None


def intro_sections(sections: list[dict[str, Any]]) -> dict[str, str]:
    """doc_id -> the section a whole-page link points at: `_intro`, else the first by order (decision 7)."""
    out: dict[str, str] = {}
    for s in sorted(sections, key=lambda s: (not s["node_id"].endswith("#_intro"), s["order"])):
        out.setdefault(s["doc_id"], s["node_id"])
    return out


Built = tuple[list[dict[str, Any]], Counter[str], dict[str, dict[str, str]], set[str]]


def build(run: Path, masks: list[dict[str, Any]]) -> Built:
    """Every candidate mention edge (no tau yet) with its link_prob, counters of what was dropped, the alias index
    and the run's section ids."""
    nodes = read_jsonl(run / "nodes.jsonl")
    sections = [n for n in nodes if n["node_type"] == "Section"]
    docs = read_jsonl(run / "corpus" / "documents.jsonl")
    in_run = {s["doc_id"] for s in sections}
    aliases = alias_index([d for d in docs if d["doc_id"] in in_run])
    max_len = max((len(a.split()) for a in aliases), default=1)
    intro = intro_sections(sections)
    sec_doc = {s["node_id"]: s["doc_id"] for s in sections}
    have_ref = {
        (e["source"], sec_doc.get(e["target"]))
        for e in read_jsonl(run / "edges_structural.jsonl")
        if e["edge_type"] == "REFERENCES"
    }

    # link_prob numerator and the anchor part of its denominator, from the corpus links minus the masked ones and
    # their siblings (same URL in an ancestor section, removed from the text by G1 too)
    corpus_edges = read_jsonl(run / "corpus" / "edges.jsonl")
    masked = {m["edge_id"] for m in masks}
    if masks:
        units = {u["unit_id"]: u for u in read_jsonl(run / "corpus" / "units.jsonl")}
        masked |= masked_sibling_edge_ids(units, corpus_edges, masks)
    anchor_to: Counter[tuple[str, str]] = Counter()
    anchor_any: Counter[str] = Counter()
    for e in corpus_edges:
        if e["edge_type"] != "REFERENCES" or e["edge_id"] in masked:
            continue
        a = norm(e["evidence"].get("anchor_text", ""))
        if a in aliases:
            k = e["evidence"].get("n_occurrences", 1)
            anchor_to[(a, e["target"].split("#")[0])] += k
            anchor_any[a] += k

    found: list[tuple[dict[str, Any], str]] = []
    plain: Counter[str] = Counter()
    for s in sections:
        for a in find_aliases(tokens(plain_text(s.get("text") or "")), aliases, max_len):
            plain[a] += 1
            found.append((s, a))

    c: Counter[str] = Counter()
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for s, a in found:
        target_doc = pick_target(aliases[a], s["doc_id"])
        if target_doc is None:
            c["dropped_ambiguous"] += 1
            continue
        if target_doc == s["doc_id"]:
            c["dropped_self"] += 1
            continue
        if (s["node_id"], target_doc) in have_ref:
            c["skipped_has_link"] += 1
            continue
        key = (s["node_id"], intro[target_doc])
        g = groups.setdefault(
            key,
            {
                "source": s["node_id"],
                "target": intro[target_doc],
                "target_doc": target_doc,
                "link_prob": -1.0,
                "count": 0,
            },
        )
        p = round(anchor_to[(a, target_doc)] / (plain[a] + anchor_any[a]), 4)
        if p > g["link_prob"]:  # the section names the page by its strongest name, whatever the word order
            g.update(alias=a, alias_source=aliases[a][target_doc], link_prob=p)
        g["count"] += 1
        c["mentions_kept_before_tau"] += 1
    c["aliases"] = len(aliases)
    c["alias_occurrences_plain"] = sum(plain.values())
    return sorted(groups.values(), key=lambda g: (g["source"], g["target"])), c, aliases, set(sec_doc)


def mask_recall(
    edges: list[dict[str, Any]],
    masks: list[dict[str, Any]],
    sections: set[str],
    tau: float,
    aliases: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Of the masks applied in this run, how many does a MENTIONS edge from the mask's section to its page find."""
    hits = {(e["source"], e["target_doc"]) for e in edges if e["link_prob"] >= tau}

    def section(m: dict[str, Any]) -> str:  # a mask sits in a block, or in a section's heading part
        u = m["source_unit_id"]
        return u if u in sections else u.rsplit("#", 1)[0]

    applied = [m for m in masks if section(m) in sections]
    named = [m for m in applied if m["target"] in aliases.get(norm(m.get("anchor_text", "")), {})]

    def rate(ms: list[dict[str, Any]]) -> dict[str, Any]:
        k = sum((section(m), m["target"]) in hits for m in ms)
        return {"n": len(ms), "found": k, "recall": round(k / len(ms), 3) if ms else None, "ci95": wilson(k, len(ms))}

    # `named`: the anchor text is one of the page's names, the only masks a name matcher can find
    return {"all_masks": rate(applied), "anchor_is_a_name": rate(named)}


def cmd_run(args: argparse.Namespace) -> None:
    masks = read_jsonl(args.masks) if args.masks else []
    edges, c, aliases, sections = build(args.run, masks)
    sweep = {
        str(t): {
            "edges": sum(e["link_prob"] >= t for e in edges),
            **({"recall": mask_recall(edges, masks, sections, t, aliases)} if masks else {}),
        }
        for t in sorted({*TAUS, args.tau})
    }
    args.out.mkdir(parents=True, exist_ok=True)
    kept = [{**e, "method": METHOD} for e in edges if e["link_prob"] >= args.tau]
    with (args.out / "mentions.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(e, sort_keys=True) + "\n" for e in kept)
    summary = {
        "run": str(args.run),
        "masks": str(args.masks) if args.masks else None,
        "tau": args.tau,
        "method": METHOD,
        "edges": len(kept),
        "counts": dict(c),
        "sweep": sweep,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


def snippet(text: str, alias: str, width: int = 300) -> str:
    """The original text (code included, people labelling need it) around the first mention of `alias` outside code,
    links and headings: the one the edge was made from (token match, so plurals are found too)."""
    skip = [(m.start(), m.end()) for r in (CODE_RE, LINK_RE, HEADING_RE) for m in r.finditer(text)]
    want = alias.split()
    at = next(
        (
            m.start()
            for m in TOKEN_RE.finditer(text.lower())
            if not any(a <= m.start() < b for a, b in skip) and tokens(text[m.start() :])[: len(want)] == want
        ),
        0,
    )
    lo = max(0, at - width // 2)
    piece = re.sub(r"\s+", " ", text[lo : lo + width]).strip()
    return ("…" if lo else "") + piece + ("…" if lo + width < len(text) else "")


def cmd_sheet(args: argparse.Namespace) -> None:
    sheet = args.out / "sheet.csv"
    if sheet.exists():
        raise SystemExit(f"{sheet} exists: label it, or delete it first")
    summary = json.loads((args.out / "summary.json").read_text(encoding="utf-8"))
    run = Path(summary["run"])
    nodes = {n["node_id"]: n for n in read_jsonl(run / "nodes.jsonl")}
    title = {d["doc_id"]: d["title"] for d in read_jsonl(run / "corpus" / "documents.jsonl")}
    edges = read_jsonl(args.out / "mentions.jsonl")
    picked = random.Random(args.seed).sample(edges, min(args.n, len(edges)))
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, SHEET_COLUMNS)
        w.writeheader()
        for k, e in enumerate(picked, 1):
            s = nodes[e["source"]]
            w.writerow(
                {
                    "pair_id": f"mn-{k:02d}",
                    "a_page": title.get(s["doc_id"], s["doc_id"]),
                    "a_heading": " > ".join(s["heading_path"]),
                    "a_snippet": snippet(s.get("text") or "", e["alias"]),
                    "alias": e["alias"],
                    "b_page": title.get(e["target_doc"], e["target_doc"]),
                    "question": QUESTION,
                    "label": "",
                    "note": "",
                    "source": e["source"],
                    "target": e["target"],
                }
            )
    print(f"{sheet}: {len(picked)} pairs to label (yes / no / unsure)")


def precision(rows: list[dict[str, str]]) -> dict[str, Any]:
    labels = Counter(r["label"].strip().lower() for r in rows)
    yes, no = labels["yes"], labels["no"]
    return {
        "labelled": yes + no,
        "yes": yes,
        "no": no,
        "unsure_or_blank": len(rows) - yes - no,
        "precision": round(yes / (yes + no), 3) if yes + no else None,
        "ci95": wilson(yes, yes + no),
    }


def cmd_score(args: argparse.Namespace) -> None:
    with (args.out / "sheet.csv").open(encoding="utf-8-sig", newline="") as f:
        print(json.dumps(precision(list(csv.DictReader(f))), indent=2))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--run", type=Path, required=True, help="G1 run: nodes.jsonl, edges_structural.jsonl, corpus/")
    r.add_argument("--masks", type=Path, help="RQ1 link_masks.jsonl the run was built with (recall, no leak)")
    r.add_argument("--tau", type=float, default=0.02, help="minimum link_prob of a kept edge")
    r.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("sheet")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--n", type=int, default=50)
    s.add_argument("--seed", type=int, default=19)
    sc = sub.add_parser("score")
    sc.add_argument("--out", type=Path, required=True)
    return p


def main() -> None:
    args = build_parser().parse_args()
    {"run": cmd_run, "sheet": cmd_sheet, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    main()

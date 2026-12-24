"""Within-document impact cases (pilot): one section of a page changes, which OTHER sections of the same page must
be looked at? The cross-document events never ask this (the destination page's sections are not candidates).

Two sources, both on the T0 knowledge base of the base run:
- fact: a confirmed fact (`data/interim/target_facts.jsonl`) that one page states in two or more sections. Each of
  those sections is a trigger once; the query is its text with the fact's value replaced by the superseding
  event's new value; gold = the page's other sections that state the fact. These are restatements: a lexical
  method finds them, so report them apart from the git cases.
- git: a commit that changed 2-5 sections of one page. The page is either still as at T0, or it changed since but
  the trigger section reads at T0 as it did just before the commit (the page before the commit comes from
  `fetch-parents`); a co-edited section that differs at T0 is left out of the scores. Trigger = the section with the
  most changed units (lines, for a page that changed since T0); the other changed sections are gold only as far as a
  review says so (`review_*.jsonl`:
  must_update -> gold, unsure -> left out of the candidates, independent_edit -> an ordinary candidate). Without a
  review they are silver. The query is the trigger section's new text only, so no gold text leaks into it.

    python experiments/impact/within_doc.py fetch-parents --config config/exp_impact.yaml   # once: pages before
    python experiments/impact/within_doc.py build --config config/exp_impact.yaml
    python experiments/impact/within_doc.py review-pack --config config/exp_impact.yaml

Writes `<dataset>/eval/within_doc/cases.jsonl` (and `review_pack.md`). The labels are provisional, not gold.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # experiments/

from depgraph.core.files import read_jsonl  # noqa: E402
from impact.audit_events import section_of  # noqa: E402
from impact.embedding import heading_parts  # noqa: E402
from impact.harness import KnowledgeBase, changed_lines, strip_front_matter  # noqa: E402

DEV_BEFORE = "2022-05-30"  # the dataset's time split of git events
LABELS = ("must_update", "independent_edit", "unsure")
RAW = "https://raw.githubusercontent.com/kubernetes/website/{sha}/{path}"  # the page at a commit (public, CC BY 4.0)
_SHA = re.compile(r"^[0-9a-f]{40}$")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*(\{#[^}]*\})?\s*#*\s*$")


def title_of(part: str) -> str | None:
    """Heading text of a `heading_parts` piece, casefolded, without a `{#anchor}`; None for text before any heading."""
    m = _HEADING.match(part.splitlines()[0])
    return m.group(1).strip().casefold() if m else None


def parts_by_title(page: str) -> dict[str | None, str] | None:
    """A raw page cut at its headings, by heading text; None when two parts share a heading (cannot be matched)."""
    out: dict[str | None, str] = {}
    for p in heading_parts(strip_front_matter(page)):
        if title_of(p) in out:
            return None
        out[title_of(p)] = p
    return out


def section_title(kb: KnowledgeBase, section: str) -> str | None:
    u = kb.units[section]
    return None if section.endswith("#_intro") else str(u["heading_path"][-1]).strip().casefold()


def fact_cases(kb: KnowledgeBase, data: Path, dataset: Path, skipped: Counter[str]) -> list[dict[str, Any]]:
    new_value, split = {}, {}
    for e in read_jsonl(dataset / "eval" / "rq3" / "synthetic_events.jsonl"):
        if e.get("change_label") == "superseding":
            new_value[e["target_fact"]["fact_id"]] = e["target_fact"]["new_value"]
    for r in read_jsonl(dataset / "eval" / "incoming_documents" / "index.jsonl"):
        if r["source"] == "synthetic":
            split["fact-" + r["event_id"].split("-")[1]] = r["split"]
    out = []
    for f in read_jsonl(data / "target_facts.jsonl"):
        by_doc: dict[str, set[str]] = defaultdict(set)
        for m in f["mentions"]:
            if (s := section_of(kb.units, m["unit_id"])) is not None:
                by_doc[m["doc_id"]].add(s)
        for doc, secs in sorted(by_doc.items()):
            if len(secs) < 2:
                continue
            fid, old = f["fact_id"], f["current_value"]
            if fid not in new_value or fid not in split:
                skipped["fact: no superseding event or split"] += 1
                continue
            for trigger in sorted(secs):
                text = kb.text[trigger]
                if old not in text:  # the mention is worded differently: no honest edit to make
                    skipped["fact: value not literally in the trigger section"] += 1
                    continue
                full = text.replace(old, new_value[fid])
                out.append(
                    {
                        "case_id": f"{fid}:{trigger}",
                        "source": "fact",
                        "split": split[fid],
                        "doc_id": doc,
                        "trigger_section": trigger,
                        "gold_sections": sorted(secs - {trigger}),
                        "drop_sections": [],
                        "query_full": full,
                        "query_diff": changed_lines(full, text) or full,
                        "label_quality": "fact restated (LLM-confirmed fact, no person)",
                        "provenance": {
                            "fact_id": fid,
                            "statement": f["fact_statement"],
                            "old": old,
                            "new": new_value[fid],
                        },
                    }
                )
    return out


def parent_events(events: list[dict[str, Any]], docs_dir: Path, id_prefix: str) -> list[dict[str, Any]]:
    """Single-page commits on a page of the T0 knowledge base that changed since T0: their page before the commit is
    not in the dataset."""
    return [
        e
        for e in events
        if e["trigger"].get("status") == "M"
        and not e.get("unchanged_since_t0")
        and e["trigger"]["doc_id"].startswith(id_prefix)
        and (docs_dir / e["trigger"]["doc_id"][len(id_prefix) :]).is_file()
    ]


def fetch_parents(a: argparse.Namespace) -> int:
    """Download each such page as it was at the commit's parent into data/interim/within_doc_parents/<event_id>.md."""
    import urllib.error
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor

    from depgraph.core.config import load_config

    dataset = Path(load_config(a.config).dataset.root)
    folder = dataset.parent / "data" / "interim" / "within_doc_parents"
    folder.mkdir(parents=True, exist_ok=True)
    events = read_jsonl(dataset.parent / "data" / "processed" / "k8s" / "events_single.jsonl")

    def get(e: dict[str, Any]) -> str:
        sha, path, out = e["parent_sha"], e["trigger"]["doc_id"], folder / f"{e['event_id']}.md"
        if out.is_file():
            return "have"
        if not _SHA.match(sha) or ".." in path or not re.fullmatch(r"[\w./-]+\.md", path):
            return "bad id"
        try:
            with urllib.request.urlopen(RAW.format(sha=sha, path=path), timeout=30) as r:  # noqa: S310 (https, fixed host)
                out.write_bytes(r.read())
            return "fetched"
        except (urllib.error.URLError, TimeoutError) as err:
            return f"failed: {getattr(err, 'code', type(err).__name__)}"

    with ThreadPoolExecutor(8) as pool:
        print(json.dumps(dict(Counter(pool.map(get, parent_events(events, dataset / "docs", a.id_prefix)))), indent=1))
    return 0


def git_cases(
    kb: KnowledgeBase,
    events: list[dict[str, Any]],
    docs_dir: Path,
    id_prefix: str,
    skipped: Counter[str],
    parents: Path | None = None,
) -> list[dict[str, Any]]:
    """`parents`: the folder `fetch-parents` wrote. Without it only the pages still as at T0 give cases."""
    by_doc: dict[str, list[str]] = defaultdict(list)
    for sec, d in kb.doc_of.items():
        by_doc[d].append(sec)
    out = []
    for e in events:
        t = e["trigger"]
        if t.get("status") != "M":
            continue
        doc = t["doc_id"]
        t0_page = docs_dir / doc[len(id_prefix) :]
        before = t0_page if e.get("unchanged_since_t0") else (parents or docs_dir) / f"{e['event_id']}.md"
        if not t0_page.is_file() or not before.is_file():
            continue
        t0 = parts_by_title(t0_page.read_text(encoding="utf-8"))
        old = t0 if before == t0_page else parts_by_title(before.read_text(encoding="utf-8"))
        new = parts_by_title(t["new_content"])
        n_units: Counter[str] = Counter()
        if before == t0_page:  # the commit's changed units are units of the T0 corpus
            for u in (*t.get("changed_unit_ids", ()), *t.get("deleted_unit_ids", ())):
                s = section_of(kb.units, u)
                if s is not None and kb.doc_of.get(s) == doc:
                    n_units[s] += 1
        elif t0 is not None and old is not None and new is not None:  # they are not: count changed lines instead
            for s in by_doc[doc]:
                title = section_title(kb, s)
                if title in t0 and title in old and title in new:
                    n = len(
                        (changed_lines(new[title], old[title]) + "\n" + changed_lines(old[title], new[title])).split()
                    )
                    if n:
                        n_units[s] = n
        if not 2 <= len(n_units) <= 5:
            continue
        if t0 is None or old is None or new is None:
            skipped["git: page missing or a heading repeats"] += 1
            continue
        diffs = {}
        drifted = []  # co-edited sections whose T0 text is not the text before the commit: cannot be judged on T0
        for s in n_units:
            title = section_title(kb, s)
            if title in old and title in new:
                diffs[s] = {
                    "added": changed_lines(new[title], old[title]),
                    "removed": changed_lines(old[title], new[title]),
                }
                if changed_lines(old[title], t0[title]) or changed_lines(t0[title], old[title]):
                    drifted.append(s)
                    del diffs[s]
        # the trigger needs new text to be a query: the section with the most changed units among those that have some
        can = [s for s in diffs if diffs[s]["added"]]
        if not can:
            skipped["git: no section with a matched heading and added text, the same at T0"] += 1
            continue
        trigger = min(can, key=lambda s: (-n_units[s], kb.units[s]["order"], s))
        others = sorted(s for s in diffs if s != trigger and (diffs[s]["added"] or diffs[s]["removed"]))
        if not others:
            skipped["git: no other section with a matched change"] += 1
            continue
        out.append(
            {
                "case_id": e["event_id"],
                "source": "git",
                "split": "dev" if e["timestamp"][:10] < DEV_BEFORE else "test",
                "doc_id": doc,
                "trigger_section": trigger,
                "gold_sections": others,
                "drop_sections": sorted(drifted),
                "query_full": new[section_title(kb, trigger)],
                "query_diff": diffs[trigger]["added"],
                "label_quality": "silver (co-edited, not reviewed)",
                "provenance": {
                    "commit_sha": e["commit_sha"],
                    "message": e["commit_meta"].get("message"),
                    "page_before": "T0" if before == t0_page else "parent commit",
                    "changed_since_t0": sorted(drifted),
                    "diffs": diffs,
                },
            }
        )
    return out


def apply_reviews(cases: list[dict[str, Any]], folder: Path) -> None:
    """Git cases take their gold from the reviews; `review_human.jsonl` (a person) beats `review_claude.jsonl`."""
    label: dict[tuple[str, str], str] = {}
    who: dict[str, str] = {}
    for name, quality in (("review_claude.jsonl", "AI-reviewed (1 judge)"), ("review_human.jsonl", "human-reviewed")):
        if (folder / name).is_file():
            for r in read_jsonl(folder / name):
                if r["label"] not in LABELS:
                    raise ValueError(f"{name}: label {r['label']!r} is not one of {LABELS}")
                label[(r["case_id"], r["section"])] = r["label"]
                who[r["case_id"]] = quality
    for c in cases:
        if c["source"] == "git" and c["case_id"] in who:
            got = {s: label.get((c["case_id"], s)) for s in c["gold_sections"]}
            missing = [s for s, v in got.items() if v is None]
            if missing:
                raise ValueError(f"{c['case_id']}: no review for {missing}")
            c["gold_sections"] = sorted(s for s, v in got.items() if v == "must_update")
            c["drop_sections"] = sorted({s for s, v in got.items() if v == "unsure"} | set(c["drop_sections"]))
            c["label_quality"] = who[c["case_id"]]


def check(cases: list[dict[str, Any]], kb: KnowledgeBase) -> None:
    for c in cases:
        ids = [c["trigger_section"], *c["gold_sections"], *c["drop_sections"]]
        assert c["trigger_section"] not in c["gold_sections"], c["case_id"]
        assert all(kb.doc_of.get(s) == c["doc_id"] for s in ids), c["case_id"]
        assert c["query_full"].strip() and c["query_diff"].strip(), c["case_id"]
    assert len({c["case_id"] for c in cases}) == len(cases)


def load(a: argparse.Namespace) -> tuple[KnowledgeBase, Path, list[dict[str, Any]], Counter[str]]:
    from depgraph.core.config import load_config

    cfg = load_config(a.config)
    dataset = Path(cfg.dataset.root)
    kb = KnowledgeBase.load(cfg.layout.corpus)
    skipped: Counter[str] = Counter()
    events = [
        *read_jsonl(dataset.parent / "data" / "processed" / "k8s" / "events_single.jsonl"),
        *read_jsonl(dataset / "eval" / "rq2" / "events.jsonl"),
    ]
    parents = dataset.parent / "data" / "interim" / "within_doc_parents"
    cases = git_cases(kb, events, dataset / "docs", a.id_prefix, skipped, parents)
    cases += fact_cases(kb, dataset.parent / "data" / "interim", dataset, skipped)
    folder = dataset / "eval" / "within_doc"
    apply_reviews(cases, folder)
    check(cases, kb)
    return kb, folder, cases, skipped


def build(a: argparse.Namespace) -> int:
    kb, folder, cases, skipped = load(a)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "cases.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for c in sorted(cases, key=lambda c: c["case_id"]):
            f.write(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n")
    per_page = Counter(kb.doc_of.values())
    summary = {
        "cases": dict(Counter(f"{c['source']}|{c['split']}" for c in cases)),
        "scorable (gold not empty)": dict(Counter(f"{c['source']}|{c['split']}" for c in cases if c["gold_sections"])),
        "label_quality": dict(Counter(c["label_quality"] for c in cases)),
        "skipped": dict(skipped),
        "pages": len({c["doc_id"] for c in cases}),
        "sections per page (min, median)": (lambda v: (v[0], v[len(v) // 2]))(
            sorted(per_page[c["doc_id"]] for c in cases)
        ),
    }
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0


def review_pack(a: argparse.Namespace) -> int:
    kb, folder, cases, _ = load(a)
    lines = ["# Within-document git cases: what each commit changed", ""]
    for c in sorted((c for c in cases if c["source"] == "git"), key=lambda c: c["case_id"]):
        p = c["provenance"]
        lines += [f"## {c['case_id']}", "", f"- page: `{c['doc_id']}`", f"- commit message: {p['message']}", ""]
        for s in (c["trigger_section"], *sorted(set(p["diffs"]) - {c["trigger_section"]})):
            role = "TRIGGER" if s == c["trigger_section"] else "co-edited"
            d = p["diffs"][s]
            lines += [f"### {role}: `{s.split('#', 1)[1]}`", "", "```diff"]
            lines += [f"- {x}" for x in d["removed"].splitlines()] + [f"+ {x}" for x in d["added"].splitlines()]
            lines += ["```", ""]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "review_pack.md").write_text("\n".join(lines), encoding="utf-8")
    print(folder / "review_pack.md")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="within_doc")
    ap.add_argument("command", choices=("build", "review-pack", "fetch-parents"))
    ap.add_argument("--config", type=Path, required=True, help="base run config: corpus and dataset.root")
    ap.add_argument("--id-prefix", default="content/en/docs/")
    a = ap.parse_args(argv)
    return {"build": build, "review-pack": review_pack, "fetch-parents": fetch_parents}[a.command](a)


if __name__ == "__main__":
    raise SystemExit(main())

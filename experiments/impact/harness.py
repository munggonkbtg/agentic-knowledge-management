"""Impact finding on the incoming-document events: one interface for every method, and the scores.

Task: an incoming document and the knowledge base as it is before the upload -> the sections of OTHER documents
that have to be looked at, best first. The labels are the event's `must_flag_units`, lifted to their sections
(`audit_events.section_of`). Sections of the page the document is uploaded to are never candidates.

A method is a function `(query text, candidate ids) -> {section id: score}`; the harness sorts (score desc, then
section id), cuts and scores. Two queries are built for every event:
- `full`: the document as uploaded (front matter removed);
- `diff`: for a document that replaces a page of the knowledge base, only the lines that are not in the old page;
  for a new page, the same as `full`.

Scores per event: recall@k and precision@k at section and document level, reciprocal rank of the first labelled
section (0 when none is ranked) and the rank at which every labelled section has been seen. The summary is the
mean over the scorable events (non-empty labels), with a bootstrap interval over events for the recalls.
Events without labels (additive documents) cannot be scored by rank and are only counted.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from impact.audit_events import Event, load_events, read_jsonl, section_of

Method = Callable[[str, Sequence[str]], dict[str, float]]
KS = (1, 3, 5, 10, 20, 50)  # 1 and 3 for the within-document task: a page has a median of 15 sections
_FRONT_MATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)


@dataclass(frozen=True)
class KnowledgeBase:
    doc_of: dict[str, str]  # section id -> doc id
    text: dict[str, str]  # section id -> heading path + own text
    units: dict[str, dict[str, Any]]

    @classmethod
    def load(cls, corpus: Path) -> KnowledgeBase:
        units = {u["unit_id"]: u for u in read_jsonl(corpus / "units.jsonl")}
        secs = {uid: u for uid, u in units.items() if u["unit_type"] == "section"}
        return cls(
            doc_of={s: u["doc_id"] for s, u in secs.items()},
            text={s: " > ".join(u["heading_path"]) + "\n" + u["text"] for s, u in secs.items()},
            units=units,
        )


@dataclass(frozen=True)
class Case:
    """One event ready to run: its queries, candidates and labels."""

    event: Event
    queries: dict[str, str]  # full, diff
    candidates: tuple[str, ...]
    gold: frozenset[str]
    drop: frozenset[str] = frozenset()  # ranked like any candidate, then left out of the scored list (`relabel`)


def strip_front_matter(text: str) -> str:
    return _FRONT_MATTER.sub("", text.lstrip("﻿"), count=1)


def changed_lines(new: str, old: str) -> str:
    """Lines of `new` that `old` does not have (compared without surrounding spaces), in order."""
    have = {line.strip() for line in old.splitlines()}
    return "\n".join(line for line in new.splitlines() if line.strip() and line.strip() not in have)


def build_cases(kb: KnowledgeBase, events: Sequence[Event], docs_dir: Path | None, id_prefix: str) -> list[Case]:
    """`docs_dir` (the dataset's docs/ folder) gives the old page of an update; without it `diff` = `full`."""
    out = []
    for e in events:
        full = strip_front_matter(e.document.read_text(encoding="utf-8"))
        diff = full
        old_page = docs_dir / e.dest_doc_id[len(id_prefix) :] if docs_dir is not None else None
        if old_page is not None and old_page.is_file():
            diff = changed_lines(full, strip_front_matter(old_page.read_text(encoding="utf-8"))) or full
        gold = {s for u in e.must_flag_units if (s := section_of(kb.units, u)) is not None}
        out.append(
            Case(
                event=e,
                queries={"full": full, "diff": diff},
                candidates=tuple(sorted(s for s, d in kb.doc_of.items() if d != e.dest_doc_id)),
                gold=frozenset(s for s in gold if kb.doc_of[s] != e.dest_doc_id),
            )
        )
    return out


def build_within_cases(kb: KnowledgeBase, rows: Sequence[dict[str, Any]], split: str) -> list[Case]:
    """Within-document task (`impact/within_doc.py` writes the rows): one section of a page changes (the trigger);
    which other sections of the SAME page have to be looked at? Candidates are the page's sections but the trigger;
    `drop_sections` (labelled unsure) are ranked, then left out of the scored list. Both queries hold only the
    trigger's text (its new text / its changed lines)."""
    by_doc: dict[str, list[str]] = {}
    for s, d in kb.doc_of.items():
        by_doc.setdefault(d, []).append(s)
    out = []
    for r in rows:
        if r["split"] != split:
            continue
        trigger, page = r["trigger_section"], by_doc[r["doc_id"]]
        gold, drop = frozenset(r["gold_sections"]), frozenset(r["drop_sections"])
        if trigger not in page or trigger in gold | drop or not gold | drop <= set(page):
            raise ValueError(f"{r['case_id']}: trigger and labels must be different sections of {r['doc_id']}")
        event = Event(
            event_id=r["case_id"],
            source="within-" + r["source"],
            upload_as="section_edit",
            classification=None,
            label_quality=r["label_quality"],
            dest_doc_id=r["doc_id"],
            must_flag_units=tuple(sorted(gold)),
            not_to_change=(),
            old_value=None,
            document=Path(trigger),  # never read: the queries come from the row
            # sections A and B that state one fact give the cases A->B and B->A: one observation, not two
            cluster=f"{r['provenance']['fact_id']}|{r['doc_id']}" if r["source"] == "fact" else None,
        )
        out.append(
            Case(
                event=event,
                queries={"full": r["query_full"], "diff": r["query_diff"]},
                candidates=tuple(sorted(s for s in page if s != trigger)),
                gold=gold,
                drop=drop,
            )
        )
    return sorted(out, key=lambda c: c.event.event_id)


def memo(method: Method) -> Method:
    """`method` with its answers kept per (query, candidates): RRF and every graph variant reuse a base method's
    scores instead of computing them again. Callers must not change the returned dict."""
    seen: dict[tuple[str, tuple[str, ...]], dict[str, float]] = {}

    def run(query: str, candidates: Sequence[str]) -> dict[str, float]:
        key = (query, tuple(candidates))
        if key not in seen:
            seen[key] = method(query, candidates)
        return seen[key]

    return run


def relabel(cases: Sequence[Case], given: dict[str, dict[str, Any]]) -> list[Case]:
    """The cases whose event is in `given` (event id -> `gold` and `drop` section ids), with those labels. `drop`
    sections stay candidates, so a method runs as it would without labels (a section that is not a candidate counts
    as the destination page's: a graph seed); they leave the ranking afterwards. Gold stays within the candidates."""
    out = []
    for c in cases:
        g = given.get(c.event.event_id)
        if g is not None:
            drop = frozenset(g["drop"])
            out.append(replace(c, gold=frozenset(g["gold"]).intersection(c.candidates) - drop, drop=drop))
    return out


def rank(scores: dict[str, float], candidates: Sequence[str]) -> list[str]:
    """Scored candidates, best first; ties by section id. Unscored candidates are not ranked."""
    allowed = set(candidates)
    return [s for s, _ in sorted(((s, v) for s, v in scores.items() if s in allowed), key=lambda x: (-x[1], x[0]))]


def score_ranking(ranked: Sequence[str], gold: frozenset[str], doc_of: dict[str, str]) -> dict[str, Any]:
    pos = {s: i for i, s in enumerate(ranked, 1)}
    found = sorted(pos[s] for s in gold if s in pos)
    gold_docs = {doc_of[s] for s in gold}
    docs_ranked = list(dict.fromkeys(doc_of[s] for s in ranked))  # a document enters at its best section
    out: dict[str, Any] = {
        "gold_sections": len(gold),
        "gold_docs": len(gold_docs),
        "ranked": len(ranked),
        "reciprocal_rank": round(1 / found[0], 4) if found else 0.0,
        "rank_all_found": found[-1] if len(found) == len(gold) else None,
    }
    for k in KS:
        hit = sum(r <= k for r in found)
        out[f"recall@{k}"] = round(hit / len(gold), 4)
        out[f"precision@{k}"] = round(hit / k, 4)
        out[f"doc_recall@{k}"] = round(len(gold_docs & set(docs_ranked[:k])) / len(gold_docs), 4)
    return out


def rank_cases(cases: Sequence[Case], method: Method, query: str) -> dict[str, list[tuple[str, float]]]:
    """Every case (scorable or not) ranked by `method` on the `query` kind: event id -> (section, score), best
    first. One call per case: the recall rows and the false-alarm counts both read it (decision 114)."""
    out = {}
    for c in cases:
        scores = method(c.queries[query], c.candidates)
        out[c.event.event_id] = [(s, scores[s]) for s in rank(scores, c.candidates) if s not in c.drop]
    return out


def evaluate(
    cases: Sequence[Case],
    method: Method,
    query: str,
    doc_of: dict[str, str],
    ranked_by_event: dict[str, list[tuple[str, float]]] | None = None,
) -> list[dict[str, Any]]:
    """One row per scorable case for `method` run on the `query` kind (full / diff); `ranked_by_event` (from
    `rank_cases`) saves calling the method again."""
    rows = []
    for c in cases:
        if not c.gold:
            continue
        if ranked_by_event is not None:
            ranked = [s for s, _ in ranked_by_event[c.event.event_id]]
        else:
            ranked = [s for s in rank(method(c.queries[query], c.candidates), c.candidates) if s not in c.drop]
        pos = {s: i for i, s in enumerate(ranked, 1)}
        rows.append(
            {
                "event_id": c.event.event_id,
                "source": c.event.source,
                "upload_as": c.event.upload_as,
                "classification": c.event.classification,
                "label_quality": c.event.label_quality,
                "cluster": c.event.cluster or c.event.event_id,
                **score_ranking(ranked, c.gold, doc_of),
                "top": ranked[:10],
                "gold_ranks": {s: pos.get(s) for s in sorted(c.gold)},  # None = not ranked
                "fact": c.event.fact,
            }
        )
    return rows


METRICS = ("reciprocal_rank", *(f"{m}@{k}" for m in ("recall", "doc_recall", "precision") for k in KS))


def by_cluster(values: Sequence[float], clusters: Sequence[str] | None) -> list[list[float]] | None:
    """The values of each cluster, or None when every value is its own cluster (independent events)."""
    if clusters is None or len(set(clusters)) == len(values):
        return None
    groups: dict[str, list[float]] = {}
    for v, c in zip(values, clusters, strict=True):
        groups.setdefault(c, []).append(v)
    return list(groups.values())


def bootstrap_interval(
    values: Sequence[float], seed: int, n: int = 2000, clusters: Sequence[str] | None = None
) -> tuple[float, float]:
    """95 % percentile interval of the mean, resampling events; with `clusters` (one name per value), whole
    clusters: events of one cluster are not independent."""
    rng = random.Random(seed)
    if groups := by_cluster(values, clusters):
        picks = ([v for g in rng.choices(groups, k=len(groups)) for v in g] for _ in range(n))
        means = sorted(sum(p) / len(p) for p in picks)
    else:
        means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return round(means[int(0.025 * n)], 4), round(means[int(0.975 * n) - 1], 4)


def summarise(rows: Sequence[dict[str, Any]], seed: int = 13) -> dict[str, Any]:
    if not rows:
        return {"events": 0}
    out: dict[str, Any] = {"events": len(rows)}
    for m in METRICS:
        vals = [float(r[m]) for r in rows]
        out[m] = round(sum(vals) / len(vals), 4)
        if not m.startswith("precision@"):
            clusters = [r.get("cluster") or r["event_id"] for r in rows]
            out[m + "_ci95"] = bootstrap_interval(vals, seed, clusters=clusters)
    out["events_all_found"] = sum(r["rank_all_found"] is not None for r in rows)
    return out


HUMAN_CHECKED = ("human-verified", "human-reviewed", "gold")  # label_quality values a person stands behind


def group_key(row: dict[str, Any]) -> str:
    return f"{row['source']}|{row['upload_as']}|{row['classification']}"


def summarise_groups(rows: Sequence[dict[str, Any]], seed: int = 13) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(group_key(r), []).append(r)
    return {
        "all": summarise(rows, seed),
        "human_checked": summarise([r for r in rows if r["label_quality"] in HUMAN_CHECKED], seed),
        "by_type": {k: summarise(v, seed) for k, v in sorted(groups.items())},
    }


def load_cases(
    corpus: Path, incoming: Path, split: str, docs_dir: Path | None, kb_prefix: str, id_prefix: str
) -> tuple[KnowledgeBase, list[Case]]:
    kb = KnowledgeBase.load(corpus)
    return kb, build_cases(kb, load_events(incoming, split, kb_prefix, id_prefix), docs_dir, id_prefix)

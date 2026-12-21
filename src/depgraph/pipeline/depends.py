"""DEPENDS logic shared by G3 (within document) and G4 (across documents): the G3 window pairs,
the counterfactual judgement, its failure / call statistics, the stop rule and the code check of the LLM's quotes.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from depgraph.clients.llm import CallResult, LLMClient, Prompt, in_order, load_prompt
from depgraph.core.config import Config
from depgraph.graph.stats import timing_stats
from depgraph.ingest.markdown import MD_LINK_RE
from depgraph.pipeline.common import progress

ANSWERS = ("yes", "no", "unsure")
DEF_USE_PROMPT = "def_use_extract"


@dataclass
class Judgement:
    source: str  # A, the section that may depend
    target: str  # B, the section it may depend on
    outcome: str  # edge | no | unsure | yes_evidence_missing | parse_error
    answer: str | None
    reason: str | None
    evidence_a: str | None
    evidence_b: str | None
    evidence_a_found: bool
    evidence_b_found: bool
    llm_call_id: str
    cache_hit: bool
    prompt_tokens: int | None
    completion_tokens: int | None
    seconds: float | None
    done_reason: str | None
    extra: dict[str, Any] = field(default_factory=dict)

    def record(self) -> dict[str, Any]:
        # cache_hit is run-specific (counted in stats); leaving it out keeps re-runs byte-identical
        d = {k: v for k, v in self.__dict__.items() if k not in ("extra", "cache_hit")}
        d.update(self.extra)
        return d


class PartialFile:
    """Records appended to a JSONL file while a step runs, flushed every FLUSH_EVERY records and on close, so a
    run that dies leaves what it judged readable outside the LLM cache. Starts empty."""

    FLUSH_EVERY = 50

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._f = path.open("w", encoding="utf-8", newline="\n")
        self._n = 0

    def add(self, record: dict[str, Any]) -> None:
        self._f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        self._n += 1
        if self._n % self.FLUSH_EVERY == 0:
            self._f.flush()

    def __enter__(self) -> PartialFile:
        return self

    def __exit__(self, *exc: object) -> None:
        self._f.close()


def heading_skipped(section: dict[str, Any], skip_headings: Sequence[str]) -> bool:
    """True when the section's own heading (the last element of its heading path) is in `skip_headings`, compared
    case-insensitively after trimming (`depends.skip_headings`)."""
    path = section.get("heading_path") or []
    return bool(path) and str(path[-1]).strip().casefold() in {h.strip().casefold() for h in skip_headings}


def window_pairs(
    sections: list[dict],
    window: int,
    min_tokens: int = 0,
    skip_headings: Sequence[str] = (),
    skipped: Counter[str] | None = None,
) -> list[tuple[str, str, int]]:
    """Directed (A, B, distance) pairs: both directions of every within-document pair at most `window` apart.

    Skipped: a section and its own ancestor (CONTAINS already says it), any section with fewer than `min_tokens`
    tokens (a heading alone has nothing to depend on or explain) and any section whose heading is in
    `skip_headings`. A skipped section keeps its place, so distances are counted as before. When `skipped` is given,
    the directed pairs each rule removed are added to it under "nested", "short" or "heading" (the first rule that
    applies)."""
    parent = {s["node_id"]: s.get("parent_id") for s in sections}

    def ancestors(node_id: str) -> set[str]:
        out: set[str] = set()
        up = parent.get(node_id)
        while up is not None and up in parent:  # stops at the Document, which is not a section
            out.add(up)
            up = parent[up]
        return out

    lineage = {s["node_id"]: ancestors(s["node_id"]) for s in sections}
    by_doc: dict[str, list[dict]] = defaultdict(list)
    for s in sections:
        by_doc[s["doc_id"]].append(s)
    count = skipped if skipped is not None else Counter()
    out = []
    for doc in sorted(by_doc):
        secs = sorted(by_doc[doc], key=lambda s: (s["order"], s["node_id"]))
        for i in range(len(secs)):
            for j in range(i + 1, min(len(secs), i + window + 1)):
                a, b = secs[i]["node_id"], secs[j]["node_id"]
                if a in lineage[b] or b in lineage[a]:
                    count["nested"] += 2
                    continue
                if min(secs[i].get("n_tokens", min_tokens), secs[j].get("n_tokens", min_tokens)) < min_tokens:
                    count["short"] += 2
                    continue
                if any(heading_skipped(s, skip_headings) for s in (secs[i], secs[j])):
                    count["heading"] += 2
                    continue
                out += [(a, b, j - i), (b, a, j - i)]
    return out


def page_title(nodes: dict[str, dict], doc_id: str) -> str:
    """Page title = the Document node's heading. (Its `text` is the whole page: never put that in a prompt.)"""
    doc = nodes.get(doc_id)
    return doc["heading_path"][0] if doc and doc.get("heading_path") else doc_id


def verdict(p: dict[str, Any] | None, text_a: str, text_b: str) -> dict[str, Any]:
    """Outcome and fields of one answer about A -> B, shared by the per-pair and the grouped judge.

    `p` is the answer's JSON object (None when it did not parse). "yes" is an edge only when both quotes are found in
    the section texts by code; an answer whose `depends` is not yes / no / unsure is a parse error."""
    d = p or {}
    answer = d.get("depends")
    answer = answer.strip().lower() if isinstance(answer, str) else None
    ev_a, ev_b = d.get("evidence_a"), d.get("evidence_b")
    found_a, found_b = quote_found(ev_a, text_a), quote_found(ev_b, text_b)
    if p is None or answer not in ANSWERS:
        outcome = "parse_error"
    elif answer == "yes":
        outcome = "edge" if (found_a and found_b) else "yes_evidence_missing"
    else:
        outcome = answer
    return {
        "outcome": outcome,
        "answer": answer,
        "reason": d.get("reason") if isinstance(d.get("reason"), str) else None,
        "evidence_a": ev_a if isinstance(ev_a, str) else None,
        "evidence_b": ev_b if isinstance(ev_b, str) else None,
        "evidence_a_found": found_a,
        "evidence_b_found": found_b,
    }


def judge(
    client: LLMClient,
    prompt: Prompt,
    nodes: dict[str, dict],
    a_id: str,
    b_id: str,
    matched_term: str | None = None,
) -> Judgement:
    a, b = nodes[a_id], nodes[b_id]
    term_block = ""
    if matched_term:
        term_block = (
            f'\nSection A uses the term "{matched_term}" and section B explains it. '
            "That alone does not decide the answer.\n"
        )
    res: CallResult = client.call(
        prompt,
        title_a=page_title(nodes, a["doc_id"]),
        heading_a=" > ".join(a["heading_path"]),
        text_a=a["text"],
        title_b=page_title(nodes, b["doc_id"]),
        heading_b=" > ".join(b["heading_path"]),
        text_b=b["text"],
        matched_term_block=term_block,
    )
    return Judgement(
        source=a_id,
        target=b_id,
        **verdict(res.parsed, a["text"], b["text"]),
        llm_call_id=res.key,
        cache_hit=res.cache_hit,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        seconds=res.seconds,
        done_reason=res.done_reason,
        extra={"matched_term": matched_term} if matched_term else {},
    )


# ---------------------------------------------------------------- grouped judge (experimental, depends.mode grouped)
# One call per section A with several candidate sections B; a verdict per B, checked exactly as the per-pair judge's.
# Not yet shown to give the same edges as the per-pair judge: `depgraph depends-compare` measures that.


def group_pairs(
    pairs: Sequence[tuple[Any, ...]], nodes: dict[str, dict], max_group_tokens: int
) -> list[tuple[str, list[str]]]:
    """Directed pairs (A, B, ...) grouped by A: [(A, [B, ...])], A in the order it first appears in `pairs`, its B
    sections in document order (doc_id, order, node_id).

    A group is split when the tokens of A plus its B sections (`n_tokens`) would exceed `max_group_tokens`; each part
    repeats A. A single B over the limit on its own stays a group of one."""
    by_a: dict[str, list[str]] = {}
    for p in pairs:
        by_a.setdefault(p[0], []).append(p[1])

    def tokens(node_id: str) -> int:
        return int(nodes[node_id].get("n_tokens") or 0)

    out: list[tuple[str, list[str]]] = []
    for a, bs in by_a.items():
        group: list[str] = []
        total = tokens(a)
        for b in sorted(set(bs), key=lambda n: (nodes[n]["doc_id"], nodes[n].get("order", 0), n)):
            if group and total + tokens(b) > max_group_tokens:
                out.append((a, group))
                group, total = [], tokens(a)
            group.append(b)
            total += tokens(b)
        out.append((a, group))
    return out


def b_block(label: str, nodes: dict[str, dict], b_id: str, matched_term: str | None) -> str:
    """One candidate section in the grouped prompt, under its label (B1, B2, ...)."""
    b = nodes[b_id]
    term = (
        f'Section A uses the term "{matched_term}" and section {label} explains it. '
        "That alone does not decide the answer.\n"
        if matched_term
        else ""
    )
    return (
        f"Section {label}\nPage: {page_title(nodes, b['doc_id'])}\nHeading path: {' > '.join(b['heading_path'])}\n"
        f"Text:\n<<<{label}\n{b['text']}\n{label}>>>\n{term}"
    )


def whole_call_failed(res: CallResult) -> bool:
    """A grouped answer that gives no B a verdict: not a JSON object with a `judgements` list, or cut at max_tokens."""
    p = res.parsed
    return res.done_reason == "length" or not isinstance(p.get("judgements") if isinstance(p, dict) else None, list)


def group_entries(res: CallResult, labels: list[str]) -> dict[str, dict[str, Any] | None]:
    """label -> that B's entry of the grouped answer, or None (a parse error for that B).

    Every B is None when the answer is not a JSON object with a `judgements` list, or was cut at max_tokens. A B is
    None when its label is missing or listed more than once. Entries with other labels are ignored."""
    if whole_call_failed(res):
        return dict.fromkeys(labels)
    items: list[Any] = res.parsed["judgements"]  # type: ignore[index]
    found: dict[str, list[dict[str, Any]]] = {label: [] for label in labels}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("b"), str) and item["b"].strip() in found:
            found[item["b"].strip()].append(item)
    return {label: (got[0] if len(got) == 1 else None) for label, got in found.items()}


def _share(total: int | None, n: int, i: int) -> int | None:
    """Item i of `total` split into n integer shares that add up to it."""
    return None if total is None else total // n + (1 if i < total % n else 0)


def judge_group(
    client: LLMClient,
    prompt: Prompt,
    nodes: dict[str, dict],
    a_id: str,
    b_ids: list[str],
    matched_terms: list[str | None] | None = None,
) -> list[Judgement]:
    """One LLM call for section A and its candidates `b_ids`: one Judgement per B, in that order.

    Each B is classified by `verdict()` as the per-pair judge does (quotes checked against A and that B). The call's
    tokens and seconds are split across its judgements, so call_stats() sums stay true; `extra` names the group's
    call id, size and the B's label (and the matched term, in G4), and has `group_call_failed` when the whole answer
    gave no verdict (`whole_call_failed`)."""
    a = nodes[a_id]
    terms = matched_terms or [None] * len(b_ids)
    labels = [f"B{i}" for i in range(1, len(b_ids) + 1)]
    res: CallResult = client.call(
        prompt,
        title_a=page_title(nodes, a["doc_id"]),
        heading_a=" > ".join(a["heading_path"]),
        text_a=a["text"],
        b_blocks="\n".join(b_block(lb, nodes, b, t) for lb, b, t in zip(labels, b_ids, terms, strict=True)),
        n_b=str(len(b_ids)),
        b_labels=", ".join(labels),
    )
    entries = group_entries(res, labels)
    failed = whole_call_failed(res)
    n = len(b_ids)
    out = []
    for i, (label, b_id, term) in enumerate(zip(labels, b_ids, terms, strict=True)):
        extra: dict[str, Any] = {"group_call_id": res.key, "group_size": n, "group_label": label}
        if term:
            extra["matched_term"] = term
        if failed:
            extra["group_call_failed"] = True
        out.append(
            Judgement(
                source=a_id,
                target=b_id,
                **verdict(entries[label], a["text"], nodes[b_id]["text"]),
                llm_call_id=res.key,
                cache_hit=res.cache_hit,
                prompt_tokens=_share(res.prompt_tokens, n, i),
                completion_tokens=_share(res.completion_tokens, n, i),
                seconds=None if res.seconds is None else res.seconds / n,
                done_reason=res.done_reason,
                extra=extra,
            )
        )
    return out


REASK_OUTCOMES = ("unsure", "yes_evidence_missing", "parse_error")  # grouped answers asked again pair by pair


def answered_by_group(j: Judgement) -> bool:
    """True for a judgement taken from a grouped answer (not re-asked with the per-pair judge)."""
    return "group_call_id" in j.extra and not j.extra.get("reasked")


def group_rates(calls: Sequence[Sequence[Judgement]]) -> dict[str, Any]:
    """The stop rule's rates over the judgements (one per B section) of these grouped calls: `failure_rates()`, as in
    pair mode, so `calls` there counts judgements."""
    return failure_rates([j for c in calls for j in c])


def calls_failed_whole(calls: Sequence[Sequence[Judgement]]) -> int:
    """Grouped calls whose whole answer gave no verdict (reported; the stop rule counts their B sections)."""
    return sum(bool(c) and bool(c[0].extra.get("group_call_failed")) for c in calls)


def call_usage(group: Sequence[Judgement]) -> CallResult:
    """One grouped call's cache hit, tokens and seconds, put back together from its judgements' shares."""

    def total(values: list[Any]) -> Any:
        known = [v for v in values if v is not None]
        return sum(known) if known else None

    j0 = group[0]
    return CallResult(
        j0.llm_call_id,
        None,
        "",
        None,
        total([j.prompt_tokens for j in group]),
        total([j.completion_tokens for j in group]),
        total([j.seconds for j in group]),
        j0.done_reason,
        cache_hit=j0.cache_hit,
    )


def run_grouped(
    cfg: Config,
    client: LLMClient,
    nodes: dict[str, dict],
    groups: list[tuple[str, list[str]]],
    pair_prompt: Prompt,
    terms: dict[tuple[str, str], str] | None = None,
    on_judgement: Callable[[Judgement], None] | None = None,
    tag: str = "depends",
) -> tuple[list[Judgement], dict[str, Any] | None, dict[str, Any]]:
    """`depends.mode: grouped` for G3 and G4: one `judge_group` call per group, then (`depends.grouped_reask`) every
    pair whose grouped outcome is unsure, yes_evidence_missing or parse_error asked again with `judge` and the
    per-pair prompt; that answer replaces the grouped one and records `reasked` and `grouped_outcome`.

    The stop rule counts the grouped calls' judgements, one per B section (`failure_rates()`, the per-pair limits),
    after the first `stop_check_at()` grouped calls and again over all of them; a stop ends the step before any
    re-ask. Grouped calls that failed as a whole are reported, not a stop reason of their own. `terms` gives G4's
    matched term per (A, B). `on_judgement` gets every judgement as it arrives, grouped ones and re-asked ones (G3's
    partial file). Returns one judgement per pair (in group order), the stop record or None, and the mode's stats."""
    gprompt = load_prompt(cfg.paths.prompts, cfg.depends.grouped_prompt)
    gclient = client.with_max_tokens(cfg.depends.grouped_max_tokens)
    pass_on = on_judgement or (lambda j: None)

    def ask(g: tuple[str, list[str]]) -> list[Judgement]:
        a, bs = g
        return judge_group(gclient, gprompt, nodes, a, bs, [terms.get((a, b)) for b in bs] if terms else None)

    calls: list[list[Judgement]] = []
    stopped: dict[str, Any] | None = None
    check_at = stop_check_at(len(groups), cfg)
    t0 = time.perf_counter()
    for k, group_js in enumerate(in_order(ask, groups, check_at, cfg.llm.concurrency), 1):
        calls.append(group_js)
        for j in group_js:
            pass_on(j)
        progress(f"{tag}:grouped", k, len(groups), t0)
        if k == check_at and (hit := stop_rule_hit(group_rates(calls), cfg, check_at)):
            stopped = {"step": "grouped", **hit}
            break
    if not stopped and (hit := whole_run_hit(group_rates(calls), cfg, len(calls), check_at)):
        stopped = {"step": "grouped", **hit}
    grouped = [j for c in calls for j in c]

    reasked: list[Judgement] = []
    if not stopped and cfg.depends.grouped_reask:
        todo = [j for j in grouped if j.outcome in REASK_OUTCOMES]
        t1 = time.perf_counter()

        def again(j: Judgement) -> Judgement:
            return judge(client, pair_prompt, nodes, j.source, j.target, matched_term=j.extra.get("matched_term"))

        for k, (old, new) in enumerate(zip(todo, in_order(again, todo, 0, cfg.llm.concurrency), strict=True), 1):
            new.extra |= {"reasked": True, "grouped_outcome": old.outcome, "group_call_id": old.llm_call_id}
            reasked.append(new)
            pass_on(new)
            progress(f"{tag}:reask", k, len(todo), t1)
    replaced = {(j.source, j.target): j for j in reasked}
    final = [replaced.get((j.source, j.target), j) for j in grouped]

    per_call = [call_usage(c) for c in calls]
    stats: dict[str, Any] = {
        "mode": "grouped",
        "grouped_prompt": gprompt.version,
        "max_group_tokens": cfg.depends.max_group_tokens,
        "grouped_max_tokens": cfg.depends.grouped_max_tokens,
        "groups": len(groups),
        "group_sizes": {str(n): c for n, c in sorted(Counter(len(bs) for _, bs in groups).items())},
        "grouped_calls": {
            **usage_stats(per_call),
            "truncated": sum(c[0].done_reason == "length" for c in calls),
            "outcomes": dict(Counter(j.outcome for j in grouped)),
        },
        "stop_rule": {
            "counted": (
                "per judgement (one per B section) of the grouped calls; checked after the first `checked_after` "
                "grouped calls and over all of them; `calls` in the rates counts judgements"
            ),
            "checked_after": check_at,
            "limit": cfg.depends.stop_max_rate,
            "first_calls": group_rates(calls[:check_at]),
            "all_calls": group_rates(calls),
            "grouped_calls_failed_whole": calls_failed_whole(calls),
            "stopped": stopped,
        },
        "reasked": {
            "enabled": cfg.depends.grouped_reask,
            "pairs": len(reasked),
            "by_grouped_outcome": dict(Counter(j.extra["grouped_outcome"] for j in reasked)),
            "outcomes": dict(Counter(j.outcome for j in reasked)),
        },
        "llm_calls_total": len(calls) + len(reasked),
        "usage_all_calls": usage_stats([*per_call, *reasked]),
    }
    return final, stopped, stats


def failure_rates(js: list[Judgement]) -> dict[str, Any]:
    n = len(js)
    c = Counter(j.outcome for j in js)
    yes = c["edge"] + c["yes_evidence_missing"]
    return {
        "calls": n,
        "parse_error": c["parse_error"],
        "evidence_missing": c["yes_evidence_missing"],
        "parse_error_rate": round(c["parse_error"] / n, 4) if n else 0.0,
        "evidence_missing_rate": round(c["yes_evidence_missing"] / n, 4) if n else 0.0,
        "evidence_missing_rate_among_yes": round(c["yes_evidence_missing"] / yes, 4) if yes else None,
    }


# ---------------------------------------------------------------- stop rule
# One rule for every LLM step of G3 and G4 (DEPENDS judgements and G4's def-use extraction).

STOP_RATES = ("parse_error_rate", "evidence_missing_rate")  # rates the rule looks at, when a step has them


def stop_check_at(total: int, cfg: Config) -> int:
    """Call number after which the stop rule is checked: `depends.stop_check_calls`, or every call when a step has
    fewer (before, a step with fewer calls was never checked)."""
    return min(total, cfg.depends.stop_check_calls)


def stop_rule_hit(rates: dict[str, Any], cfg: Config, after_calls: int) -> dict[str, Any] | None:
    """The plan's stop rule: after the first `stop_check_at()` calls, stop when parse
    failures or missing evidence exceed `depends.stop_max_rate`.

    `rates` holds the STOP_RATES the step has (`failure_rates()` for judgements; def-use has only parse errors),
    rounded to 4 decimals. Returns the stop record, or None to go on. ValueError if `rates` has none of them, so a
    misspelled key cannot switch the rule off."""
    present = [k for k in STOP_RATES if k in rates]
    if not present:
        raise ValueError(f"stop rule: rates {sorted(rates)} hold none of {STOP_RATES}")
    lim = cfg.depends.stop_max_rate
    if any(rates[k] > lim for k in present):
        return {"after_calls": after_calls, "limit": lim, **rates}
    return None


def whole_run_hit(rates: dict[str, Any], cfg: Config, calls: int, checked_at: int) -> dict[str, Any] | None:
    """The same rule over every call of the step, at its end (QA-015): answers that went bad after the
    first-calls check stop the run too. Not checked again when the step had no more calls than the first check."""
    if calls <= checked_at:
        return None
    hit = stop_rule_hit(rates, cfg, calls)
    return {"scope": "whole_run", **hit} if hit else None


STOP_MESSAGE = "parse failures or missing evidence over the limit (first calls or the whole run)"


def usage_stats(results: Sequence[CallResult | Judgement]) -> dict[str, Any]:
    """Calls, cache hits, tokens and timing of a step's LLM calls (written into the G3 / G4 stats)."""
    new = sum(not r.cache_hit for r in results)
    return {
        "calls": len(results),
        "cache_hits": len(results) - new,
        "new_calls": new,
        "prompt_tokens": sum(r.prompt_tokens or 0 for r in results),
        "completion_tokens": sum(r.completion_tokens or 0 for r in results),
        **timing_stats([r.seconds for r in results if r.seconds is not None]),
    }


def call_stats(js: list[Judgement]) -> dict[str, Any]:
    return {
        **usage_stats(js),
        "outcomes": dict(Counter(j.outcome for j in js)),
        "answers": dict(Counter(j.answer or "none" for j in js)),
        "answer_truncated": sum(j.done_reason == "length" for j in js),
        **{k: v for k, v in failure_rates(js).items() if k != "calls"},
    }


# ---------------------------------------------------------------- evidence check
# Code check that a quote returned by the LLM really occurs in the section text (never trust the LLM).
#
# Matching is exact after a light normalisation applied to BOTH sides:
# - Unicode NFKC, curly quotes/dashes to ASCII
# - markdown emphasis and code markers (`*`, `_` at a word's edge, `` ` ``) and link targets (`[text](url)` -> text)
#   removed, since models often drop them
# - all whitespace runs collapsed to one space
# - the quote's own surrounding quote marks, ellipses and trailing sentence punctuation trimmed
# Case, words and word order must match. Quotes shorter than MIN_CHARS do not count as evidence.

MIN_CHARS = 8
_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})
_MARKUP = re.compile(r"[`*]|(?<!\w)_+|_+(?!\w)")  # `_` inside a word (snake_case) stays
_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_TRANS)
    t = _MARKUP.sub("", MD_LINK_RE.sub(r"\1", t))
    return _WS.sub(" ", t).strip()


def clean_quote(quote: str) -> str:
    q = normalise(quote)
    q = q.strip(" \"'")
    q = re.sub(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$", "", q)
    return q.rstrip(" .,;:").strip(" \"'")


def quote_found(quote: str | None, text: str) -> bool:
    if not isinstance(quote, str):
        return False
    q = clean_quote(quote)
    return len(q) >= MIN_CHARS and q in normalise(text)

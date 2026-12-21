"""DEPENDS logic shared by G3 (within document) and G4 (across documents): the G3 window pairs,
the counterfactual judgement, its failure / call statistics, the stop rule and the code check of the LLM's quotes.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from depgraph.clients.llm import CallResult, LLMClient, Prompt
from depgraph.core.config import Config
from depgraph.graph.stats import timing_stats
from depgraph.ingest.markdown import MD_LINK_RE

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
    p = res.parsed or {}
    answer = p.get("depends")
    answer = answer.strip().lower() if isinstance(answer, str) else None
    ev_a, ev_b = p.get("evidence_a"), p.get("evidence_b")
    found_a, found_b = quote_found(ev_a, a["text"]), quote_found(ev_b, b["text"])
    if res.parsed is None or answer not in ANSWERS:
        outcome = "parse_error"
    elif answer == "yes":
        outcome = "edge" if (found_a and found_b) else "yes_evidence_missing"
    else:
        outcome = answer
    return Judgement(
        source=a_id,
        target=b_id,
        outcome=outcome,
        answer=answer,
        reason=p.get("reason") if isinstance(p.get("reason"), str) else None,
        evidence_a=ev_a if isinstance(ev_a, str) else None,
        evidence_b=ev_b if isinstance(ev_b, str) else None,
        evidence_a_found=found_a,
        evidence_b_found=found_b,
        llm_call_id=res.key,
        cache_hit=res.cache_hit,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        seconds=res.seconds,
        done_reason=res.done_reason,
        extra={"matched_term": matched_term} if matched_term else {},
    )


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

"""The pilot's upload classifier: one LLM call per uploaded document -> additive, superseding or conflicting, with
the evidence unit ids and a short quote.

The call goes through `depgraph.clients.llm.LLMClient`, so the answer is cached in `<paths.cache>/llm.sqlite` and
the request carries the config's `llm.temperature` (0 in config/exp_impact.yaml) and `seed`; both are in the cache
key. `make_client` paces request starts to 10 per 5 minutes on the client side; cache hits are not paced.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from depgraph.clients.llm import LLMClient, Prompt, RateLimiter
from depgraph.core.config import Config

CLASSES = ("additive", "superseding", "conflicting")
PROMPT = "impact_classify"
MAX_REQUESTS, WINDOW_S = 10, 300.0
MAX_TOKENS = 4096  # the classifier's own answer limit, not llm.max_tokens (which G3 / G4 use)


def make_client(
    cfg: Config,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    max_tokens: int = MAX_TOKENS,
) -> LLMClient:
    """A client that asks with `max_tokens` as the answer limit (part of the request, so of the cache key)."""
    if cfg.llm.temperature != 0:
        raise ValueError(f"the classifier runs at temperature 0; the config has llm.temperature {cfg.llm.temperature}")
    client = LLMClient(cfg.model_copy(update={"llm": cfg.llm.model_copy(update={"max_tokens": max_tokens})}))
    client.limiter = RateLimiter(MAX_REQUESTS, clock, sleep)
    client.limiter.WINDOW_S = WINDOW_S  # the limiter counts starts per WINDOW_S; its default window is 60 s
    return client


def classify(
    client: LLMClient,
    prompt: Prompt,
    document: str,
    upload_as: str,
    units: Sequence[tuple[str, str]],
    max_document_chars: int = 24000,
    max_unit_chars: int = 2000,
) -> dict[str, Any]:
    """`units`: (unit id, text) of the top affected units. Returns `classification` (None when the answer cannot be
    used: then `failure` is `cut` (the answer hit the token limit), `unparsable` (not a JSON object) or `invalid`
    (a class outside the three, or evidence ids that were not shown), and `error` says why. A failure is never a
    class. Also `evidence_unit_ids`, `quote` and what was sent and used (`llm`, with the completion tokens).
    shortcut: texts are cut by characters, not tokens; use the tokenizer if answers are cut at the model's context"""
    shown = "\n\n".join(f"[{uid}]\n{text[:max_unit_chars]}" for uid, text in units) or "(none)"
    res = client.call(
        prompt,
        upload_as=upload_as,
        document=document[:max_document_chars],
        n_units=str(len(units)),
        units=shown,
    )
    out: dict[str, Any] = {
        "classification": None,
        "evidence_unit_ids": [],
        "quote": None,
        "failure": None,
        "error": None,
        "llm": {
            "key": res.key,
            "cache_hit": res.cache_hit,
            "prompt_version": prompt.version,
            "units_shown": len(units),
            "document_cut": len(document) > max_document_chars,
            "done_reason": res.done_reason,
            "prompt_tokens": res.prompt_tokens,
            "completion_tokens": res.completion_tokens,
            "max_tokens": client.cfg.llm.max_tokens,
        },
    }
    if res.done_reason == "length":  # cut at the token limit: whatever part arrived is not an answer
        out.update(failure="cut", error=f"the answer was cut at max_tokens {client.cfg.llm.max_tokens}")
        return out
    answer = res.parsed
    if not isinstance(answer, dict):
        out.update(failure="unparsable", error="the answer is not a JSON object")
        return out
    ids, quote = answer.get("evidence_unit_ids"), answer.get("quote")
    out["llm"]["answered"] = answer.get("classification")
    known = {uid for uid, _ in units}
    if answer.get("classification") not in CLASSES:
        out["error"] = f"classification {answer.get('classification')!r} is not one of {CLASSES}"
    elif not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        out["error"] = "evidence_unit_ids is not a list of strings"
    elif unknown := sorted(set(ids) - known):
        out["error"] = f"evidence_unit_ids not among the units shown: {unknown}"
    else:
        out.update(classification=answer["classification"], evidence_unit_ids=ids)
        out["quote"] = quote if isinstance(quote, str) else None
    if out["error"]:
        out["failure"] = "invalid"
    return out


def usage_report(lines: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Over the results lines the classifier ran on: completion tokens per call (minimum, median, maximum), and
    the failures by kind. Used to set the answer limit."""
    import statistics

    ran = [r for r in lines if "llm" in r]
    tokens = sorted(r["llm"]["completion_tokens"] for r in ran if r["llm"].get("completion_tokens") is not None)
    kinds = [r["failure"] for r in ran if r.get("failure")]
    return {
        "calls": len(ran),
        "cache_hits": sum(bool(r["llm"]["cache_hit"]) for r in ran),
        "max_tokens": sorted({r["llm"].get("max_tokens") for r in ran}, key=str),
        "completion_tokens": {"min": tokens[0], "median": statistics.median(tokens), "max": tokens[-1]}
        if tokens
        else None,
        "calls_without_token_count": len(ran) - len(tokens),
        "cut": kinds.count("cut"),
        "unparsable": kinds.count("unparsable"),
        "invalid": kinds.count("invalid"),
        "failed_events": {r["event_id"]: r["failure"] for r in ran if r.get("failure")},
    }

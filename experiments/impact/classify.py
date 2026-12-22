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


def make_client(
    cfg: Config, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep
) -> LLMClient:
    if cfg.llm.temperature != 0:
        raise ValueError(f"the classifier runs at temperature 0; the config has llm.temperature {cfg.llm.temperature}")
    client = LLMClient(cfg)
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
    used, with `error` saying why), `evidence_unit_ids`, `quote` and what was sent.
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
        "error": None,
        "llm": {
            "key": res.key,
            "cache_hit": res.cache_hit,
            "prompt_version": prompt.version,
            "units_shown": len(units),
            "document_cut": len(document) > max_document_chars,
            "done_reason": res.done_reason,
        },
    }
    answer = res.parsed
    if not isinstance(answer, dict):
        out["error"] = "the answer is not a JSON object"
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
    return out

"""Environment checks for G0 and `depgraph check-llm`: LLM server, embedding tokenizer, Neo4j Aura.

Never prints credentials. URLs, bodies and answers come from depgraph.clients.llm, the same code the pipeline uses.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from depgraph.clients.llm import (
    ERROR_TEXT_CHARS,
    LLMError,
    auth_headers,
    auth_summary,
    chat_body,
    http_timeout,
    models_url,
    parse_answer,
    post_chat,
    served_models,
    think_switch,
    unreachable_message,
)
from depgraph.clients.neo4j_store import load_credentials, open_driver, server_version
from depgraph.core.config import Config, repo_root

MODELS_TIMEOUT_S = 10  # listing models is quick; a slow answer means the server is not healthy
SMOKE_MAX_TOKENS = 16  # enough tokens for the one-word smoke answer


def check_llm(cfg: Config) -> dict[str, Any]:
    """Is the LLM server reachable, does it serve llm.model, and does one tiny chat call work?"""
    llm = cfg.llm
    out: dict[str, Any] = {"base_url": llm.base_url, "model": llm.model, "auth": auth_summary(cfg)}
    headers = auth_headers(cfg)
    if cfg.env_overrides:
        out["from_env"] = cfg.env_overrides
    try:
        r = httpx.get(
            models_url(llm), timeout=httpx.Timeout(MODELS_TIMEOUT_S, connect=llm.connect_timeout_s), headers=headers
        )
    except httpx.TransportError as e:
        out["ok"] = False
        out["error"] = unreachable_message(llm, cfg.config_file, 1, e)
        return out
    if r.status_code >= 400:
        out["ok"] = False
        out["error"] = f"HTTP {r.status_code} from {models_url(llm)}: {r.text[:ERROR_TEXT_CHARS]}"
        if r.status_code in (401, 403):
            out["error"] += f" (set LLM_API_KEY in .env; it is sent in header {llm.api_key_header})"
        if r.status_code == 404:
            out["error"] += " (LLM_BASE_URL of an OpenAI-compatible server usually ends in /v1)"
        return out
    try:
        data = r.json()
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        models = served_models(data)
    except ValueError:
        out["ok"] = False
        out["error"] = (
            f"{models_url(llm)} did not return a JSON object; is LLM_BASE_URL an OpenAI-compatible /v1 endpoint?"
        )
        return out
    out["model_available"] = llm.model in models
    out["models_listed"] = models
    if not out["model_available"]:
        out["ok"] = False
        out["error"] = f"model {llm.model!r} is not served at {llm.base_url}; set LLM_MODEL to one of models_listed"
        return out

    messages = [{"role": "user", "content": "Reply with the single word OK."}]
    body = chat_body(llm, messages, think_switch(llm), {"max_tokens": SMOKE_MAX_TOKENS})
    t0 = time.perf_counter()
    try:
        # same retries as the pipeline: the first call may fail while the server is still loading the model
        with httpx.Client(timeout=http_timeout(llm), headers=headers) as http:
            data, seconds = post_chat(http, llm, body, cfg.config_file)
        ans = parse_answer(data)
    except LLMError as e:
        out["ok"] = False
        out["error"] = str(e)
        out["seconds"] = round(time.perf_counter() - t0, 2)
        return out
    out["smoke_call"] = {
        "seconds": round(seconds, 2),
        "content": ans.content[:80],
        "thinking_chars": len(ans.thinking or ""),
        "done_reason": ans.done_reason,
        "prompt_tokens": ans.prompt_tokens,
        "completion_tokens": ans.completion_tokens,
        "note": "the context length is the server's own setting",
    }
    if not llm.thinking and ans.thinking:
        # a warning, not a failure: runs recorded with the old switch must stay repeatable
        out["warning"] = (
            "llm.thinking is false but the server sent reasoning: every call pays for it. "
            'Set llm.reasoning_effort: "none" (new cache keys), or switch thinking off on the server.'
        )
    out["ok"] = True
    return out


def check_tokenizer(cfg: Config) -> dict[str, Any]:
    try:
        from depgraph.clients.embedding import embedding_token_count

        n = embedding_token_count(cfg.embedding, "Pods are the smallest deployable units.")
        return {
            "ok": True,
            "model": cfg.embedding.model,
            "sample_tokens": n,
            "note": "tokenizer only; model weights are loaded in G2",
        }
    except Exception as e:  # noqa: BLE001 - G0 reports every failure instead of stopping
        return {"ok": False, "model": cfg.embedding.model, "error": f"{type(e).__name__}: {e}"}


def check_embedding(cfg: Config) -> dict[str, Any]:
    """Embed one sentence with the configured provider (loads the local model, or calls the API); not cached."""
    try:
        from depgraph.clients.embedding import _encode

        vecs, info = _encode(cfg, ["Pods are the smallest deployable units."])
        return {"ok": True, "provider": cfg.embedding.provider, "model": cfg.embedding.model, **info}
    except Exception as e:  # noqa: BLE001 - reported, not raised, like the other checks
        return {
            "ok": False,
            "provider": cfg.embedding.provider,
            "model": cfg.embedding.model,
            "error": f"{type(e).__name__}: {e}",
        }


def check_neo4j(cfg: Config) -> dict[str, Any]:
    creds = load_credentials(repo_root(cfg.config_file) / ".env")
    if isinstance(creds, list):
        return {"ok": None, "status": "not checked: NEO4J_* not set in .env"}
    uri, auth = creds
    try:
        with open_driver(uri, auth) as drv:
            drv.verify_connectivity()
            return {"ok": True, **server_version(drv)}
    except Exception as e:  # noqa: BLE001 - G0 reports every failure instead of stopping
        # only the exception type: never risk echoing connection details into stats or logs
        return {"ok": False, "error": type(e).__name__}

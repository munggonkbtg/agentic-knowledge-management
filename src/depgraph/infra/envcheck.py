"""Environment checks for G0: Ollama, embedding tokenizer, Neo4j Aura. Never prints credentials."""

from __future__ import annotations

import time
from typing import Any

import httpx

from depgraph.config import Config
from depgraph.infra.llm import ERROR_TEXT_CHARS, MAX_ATTEMPTS, RETRY_BACKOFF_S
from depgraph.infra.neo4j_store import load_credentials, server_version

TAGS_TIMEOUT_S = 10  # GET /api/tags only lists local models
SMOKE_NUM_PREDICT = 16  # enough tokens for the one-word smoke answer


def check_ollama(cfg: Config) -> dict[str, Any]:
    base = cfg.llm.base_url.rstrip("/")
    out: dict[str, Any] = {"base_url": base, "model": cfg.llm.model}
    try:
        r = httpx.get(f"{base}/api/tags", timeout=TAGS_TIMEOUT_S)
        r.raise_for_status()
        models = sorted(m["name"] for m in r.json().get("models", []))
        out["model_available"] = cfg.llm.model in models
        out["models_listed"] = models
    except Exception as e:  # noqa: BLE001 - G0 reports every failure instead of stopping
        out["ok"] = False
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    if not out["model_available"]:
        out["ok"] = False
        return out
    body = {
        "model": cfg.llm.model,
        "stream": False,
        "think": False,
        "options": {"num_predict": SMOKE_NUM_PREDICT, "num_ctx": cfg.llm.num_ctx},
        "messages": [{"role": "user", "content": "Reply with the single word OK."}],
    }
    errors: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):  # first call may fail while Ollama is still loading the model
        t0 = time.perf_counter()
        try:
            r = httpx.post(f"{base}/api/chat", json=body, timeout=cfg.llm.timeout_s)
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:ERROR_TEXT_CHARS]}")
            data = r.json()
            msg = data["message"]
            out["smoke_call"] = {
                "attempt": attempt,
                "seconds": round(time.perf_counter() - t0, 2),
                "content": (msg.get("content") or "")[:80],
                "thinking_chars": len(msg.get("thinking") or ""),
                "done_reason": data.get("done_reason"),
                "prompt_tokens": data.get("prompt_eval_count"),
                "completion_tokens": data.get("eval_count"),
                "note": "native /api/chat with think=false",
            }
            out["ok"] = True
            break
        except Exception as e:  # noqa: BLE001 - every failure is recorded in the G0 stats
            errors.append(f"attempt {attempt}: {type(e).__name__}: {e}")
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_S * attempt)
    else:
        out["ok"] = False
    if errors:
        out["errors"] = errors
    return out


def check_tokenizer(cfg: Config) -> dict[str, Any]:
    try:
        from depgraph.infra.tokens import embedding_token_count

        n = embedding_token_count(cfg.embedding, "Pods are the smallest deployable units.")
        return {
            "ok": True,
            "model": cfg.embedding.model,
            "sample_tokens": n,
            "note": "tokenizer only; model weights are loaded in G2",
        }
    except Exception as e:  # noqa: BLE001 - G0 reports every failure instead of stopping
        return {"ok": False, "model": cfg.embedding.model, "error": f"{type(e).__name__}: {e}"}


def check_neo4j(cfg: Config) -> dict[str, Any]:
    creds = load_credentials(cfg.config_file.parent.parent / ".env")
    if isinstance(creds, list):
        return {"ok": None, "status": "not checked: NEO4J_* not set in .env"}
    uri, auth = creds
    try:
        from neo4j import GraphDatabase

        with GraphDatabase.driver(uri, auth=auth) as drv:
            drv.verify_connectivity()
            return {"ok": True, **server_version(drv)}
    except Exception as e:  # noqa: BLE001 - G0 reports every failure instead of stopping
        # only the exception type: never risk echoing connection details into stats or logs
        return {"ok": False, "error": type(e).__name__}

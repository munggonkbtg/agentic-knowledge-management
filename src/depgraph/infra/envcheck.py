"""Environment checks for G0: Ollama, embedding tokenizer, Neo4j Aura. Never prints credentials."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from dotenv import load_dotenv

from depgraph.config import Config

NEO4J_KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")


def check_ollama(cfg: Config) -> dict[str, Any]:
    base = cfg.llm.base_url.rstrip("/")
    out: dict[str, Any] = {"base_url": base, "model": cfg.llm.model}
    try:
        r = httpx.get(f"{base}/api/tags", timeout=10)
        r.raise_for_status()
        models = sorted(m["name"] for m in r.json().get("models", []))
        out["model_available"] = cfg.llm.model in models
        out["models_listed"] = models
    except Exception as e:  # noqa: BLE001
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
        "options": {"num_predict": 16, "num_ctx": cfg.llm.num_ctx},
        "messages": [{"role": "user", "content": "Reply with the single word OK."}],
    }
    errors: list[str] = []
    for attempt in range(1, 4):  # first call may fail while Ollama is still loading the model
        t0 = time.perf_counter()
        try:
            r = httpx.post(f"{base}/api/chat", json=body, timeout=cfg.llm.timeout_s)
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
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
        except Exception as e:  # noqa: BLE001
            errors.append(f"attempt {attempt}: {type(e).__name__}: {e}")
            time.sleep(5 * attempt)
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
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "model": cfg.embedding.model, "error": f"{type(e).__name__}: {e}"}


def check_neo4j(cfg: Config) -> dict[str, Any]:
    load_dotenv(cfg.config_file.parent.parent / ".env", override=True)  # .env wins over the shell
    if not all(os.environ.get(k) for k in NEO4J_KEYS):
        return {"ok": None, "status": "not checked: NEO4J_* not set in .env"}
    try:
        from neo4j import GraphDatabase

        with GraphDatabase.driver(
            os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"])
        ) as drv:
            drv.verify_connectivity()
            info = drv.get_server_info()
            rec = drv.execute_query(
                "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition"
            ).records
        return {
            "ok": True,
            "agent": info.agent,
            "components": [{"name": r["name"], "versions": r["versions"], "edition": r["edition"]} for r in rec],
        }
    except Exception as e:  # noqa: BLE001
        # only the exception type: never risk echoing connection details into stats or logs
        return {"ok": False, "error": type(e).__name__}

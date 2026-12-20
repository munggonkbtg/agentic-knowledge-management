"""Viewer settings from environment variables (`DEPGRAPH_VIZ_*`). Neo4j credentials are NOT here: they come from
the `.env` file through `depgraph.clients.neo4j_store.load_credentials`, exactly like G5."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PREFIX = "DEPGRAPH_VIZ_"
DEFAULT_UPLOAD_CONFIG = Path("config/data.yaml")  # the one config with upload.enabled (README); used when it exists


def _int(name: str, default: int) -> int:
    raw = os.environ.get(PREFIX + name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{PREFIX}{name} must be an integer, got {raw!r}") from None


def _upload_config(raw: str | None) -> Path | None:
    """Unset: config/data.yaml when it exists, so one viewer also uploads. Set but empty: uploads off."""
    if raw is None:
        return DEFAULT_UPLOAD_CONFIG if DEFAULT_UPLOAD_CONFIG.is_file() else None
    return Path(raw) if raw else None


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"  # local only by default; see viz/README.md before binding to 0.0.0.0
    port: int = 8765  # not 8000: config/*.yaml put the LLM server there
    env_file: Path = Path(".env")  # NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD
    database: str | None = None  # Neo4j database name; None = the server default
    static_dir: Path = Path("web/dist")  # built frontend; served at / when it exists
    overview_limit: int = 300  # default node cap of /api/graph
    max_nodes: int = 2000  # hard cap of every `limit` parameter
    max_edges: int = 5000  # edges returned with one node set
    preview_chars: int = 280  # section text sent with graph nodes (full text only from /api/node)
    upload_config: Path | None = None  # depgraph YAML with upload.enabled; uploads only on a loopback host

    @classmethod
    def from_env(cls) -> Settings:
        d = cls()
        env = os.environ
        return cls(
            host=env.get(PREFIX + "HOST") or d.host,
            port=_int("PORT", d.port),
            env_file=Path(env.get(PREFIX + "ENV_FILE") or d.env_file),
            database=env.get(PREFIX + "DATABASE") or None,
            static_dir=Path(env.get(PREFIX + "STATIC_DIR") or d.static_dir),
            overview_limit=_int("OVERVIEW_LIMIT", d.overview_limit),
            max_nodes=_int("MAX_NODES", d.max_nodes),
            max_edges=_int("MAX_EDGES", d.max_edges),
            preview_chars=_int("PREVIEW_CHARS", d.preview_chars),
            upload_config=_upload_config(env.get(PREFIX + "UPLOAD_CONFIG")),
        )

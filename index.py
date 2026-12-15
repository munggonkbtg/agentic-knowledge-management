"""Vercel entrypoint for the graph viewer (viz/README.md, "Deploy on Vercel").

Vercel looks for a top-level `app` in a root-level `index.py`. Locally, keep using `uv run depgraph-viz`.

The build (vercel.json) writes the frontend to `web/dist`, which `create_app` mounts as StaticFiles; Vercel's
FastAPI preset finds that mount and serves the files from its CDN (decision 67). The Neo4j credentials are project
environment variables: `load_credentials` falls back to os.environ when there is no `.env` file.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))  # src layout: Vercel installs the dependencies, not this project

from dataclasses import replace  # noqa: E402

from depgraph_viz.app import create_app  # noqa: E402
from depgraph_viz.settings import Settings  # noqa: E402

# Vercel serves the app under its own domains, never on loopback: the loopback Host check (decision 115) stays off
app = create_app(replace(Settings.from_env(), host="0.0.0.0"))

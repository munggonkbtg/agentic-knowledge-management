"""Vercel entrypoint for the graph viewer (viz/README.md, "Deploy on Vercel").

Vercel looks for a top-level `app` in a root-level `index.py`. Locally, keep using `uv run depgraph-viz`.

On Vercel the built frontend is in `public/` (served by Vercel's CDN, not by this app) and the Neo4j credentials
are project environment variables: `load_credentials` falls back to os.environ when there is no `.env` file.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))  # src layout: Vercel installs requirements.txt, not this project

from depgraph_viz.app import create_app  # noqa: E402

app = create_app()

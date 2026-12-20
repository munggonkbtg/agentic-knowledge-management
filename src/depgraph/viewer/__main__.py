"""`depgraph-viz` (or `python -m depgraph.viewer`): start the viewer on DEPGRAPH_VIZ_HOST:DEPGRAPH_VIZ_PORT."""

from __future__ import annotations

import logging
import sys

from depgraph.clients.neo4j_store import load_credentials
from depgraph.viewer.settings import Settings


def main() -> int:
    import uvicorn

    from depgraph.viewer.app import create_app

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        cfg = Settings.from_env()
    except ValueError as e:
        print(f"STOP: {e}", file=sys.stderr)
        return 2
    missing = load_credentials(cfg.env_file)
    if isinstance(missing, list):
        print(f"STOP: {', '.join(missing)} not set in {cfg.env_file} (see .env.example)", file=sys.stderr)
        return 2
    print(f"depgraph viewer on http://{cfg.host}:{cfg.port}", file=sys.stderr)
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info", server_header=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

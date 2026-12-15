"""E3: which viewer routes check the Host header (DNS rebinding) and what they return."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from depgraph_viz import queries as q  # noqa: E402
from test_viz import RUN, SEC, client, node  # noqa: E402

FULL = {q.NODE_DETAIL: [{"node": node(SEC), "props": {"text": "the whole section text"}, "degree": [["CONTAINS", 1]]}]}
REBOUND = {"host": "attacker.example:8000"}  # a page on attacker.example whose name now points at 127.0.0.1


def test_read_routes_refuse_a_foreign_host_header() -> None:
    """Correct: like the upload routes, the read routes answer only to a loopback Host, so a rebound name cannot
    read section text from a viewer running on the user's machine."""
    c, _ = client(FULL)
    assert c.get("/api/node", params={"run_id": RUN, "node_id": SEC}, headers=REBOUND).status_code == 403


@pytest.mark.parametrize("path", ["/api/runs", "/api/graph", "/api/search", "/api/capabilities", "/api/docs",
                                  "/api/openapi.json"])  # fmt: skip
def test_every_api_route_refuses_a_foreign_host_on_loopback(path: str) -> None:
    """QA-021 (decision 115). Before: /api/node, /api/graph, /api/search, /api/runs, /api/docs answered any Host."""
    c, _ = client(FULL)
    assert c.get(path, headers=REBOUND).status_code == 403


def test_a_server_not_on_loopback_answers_any_host() -> None:
    """Vercel (index.py) and a deliberate 0.0.0.0 bind serve other names; the check is only for a loopback bind."""
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from depgraph_viz.app import create_app
    from test_viz import SETTINGS, repo

    r, _ = repo(FULL)
    c = TestClient(create_app(replace(SETTINGS, host="0.0.0.0"), repository=r))
    res = c.get("/api/node", params={"run_id": RUN, "node_id": SEC}, headers={"host": "kms.vercel.app"})
    assert res.status_code == 200


def test_upload_guard_refuses_a_foreign_host() -> None:
    from starlette.requests import Request

    from depgraph_upload.api import cross_site_reason

    req = Request({"type": "http", "method": "GET", "path": "/api/kb", "headers": [(b"host", b"attacker.example")]})
    assert cross_site_reason(req) is not None


def test_the_vercel_entry_point_answers_its_own_domain() -> None:
    """index.py is what Vercel runs (decision 115): its app must not apply the loopback check."""
    import importlib.util
    from pathlib import Path

    from fastapi.testclient import TestClient

    spec = importlib.util.spec_from_file_location("vercel_index", Path(__file__).parents[2] / "index.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = TestClient(mod.app).get("/api/openapi.json", headers={"host": "kms-viewer.vercel.app"})
    assert res.status_code == 200 and res.json()["info"]["title"] == "depgraph viewer"

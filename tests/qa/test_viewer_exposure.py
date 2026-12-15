"""E3: which viewer routes check the Host header (DNS rebinding) and what they return."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from depgraph_viz import queries as q  # noqa: E402
from test_viz import RUN, SEC, client, node  # noqa: E402

FULL = {q.NODE_DETAIL: [{"node": node(SEC), "props": {"text": "the whole section text"}, "degree": [["CONTAINS", 1]]}]}
REBOUND = {"host": "attacker.example:8000"}  # a page on attacker.example whose name now points at 127.0.0.1


@pytest.mark.xfail(strict=True, reason="QA-021")
def test_read_routes_refuse_a_foreign_host_header() -> None:
    """Correct: like the upload routes, the read routes answer only to a loopback Host, so a rebound name cannot
    read section text from a viewer running on the user's machine."""
    c, _ = client(FULL)
    assert c.get("/api/node", params={"run_id": RUN, "node_id": SEC}, headers=REBOUND).status_code == 403


def test_read_routes_answer_a_foreign_host_with_full_text() -> None:
    """Evidence for QA-021: /api/node (and /api/graph, /api/search, /api/runs) answer any Host; same-origin after
    rebinding, so CORS does not help."""
    c, _ = client(FULL)
    res = c.get("/api/node", params={"run_id": RUN, "node_id": SEC}, headers=REBOUND)
    assert res.status_code == 200 and res.json()["properties"]["text"] == "the whole section text"
    assert c.get("/api/runs", headers=REBOUND).status_code == 200


def test_upload_guard_refuses_a_foreign_host() -> None:
    from starlette.requests import Request

    from depgraph_upload.api import cross_site_reason

    req = Request({"type": "http", "method": "GET", "path": "/api/kb", "headers": [(b"host", b"attacker.example")]})
    assert cross_site_reason(req) is not None

"""The upload routes in the viewer app: every endpoint, the error codes, and the
conditions under which the routes are attached at all. Stages are the Runner of qa/harness.py."""

# ruff: noqa: F811 - `env` is a fixture imported from test_upload_service and used as a test argument

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from test_upload_service import (  # noqa: E402, F401 - env is a fixture
    NEW_PAGE,
    NEW_SETUP,
    SETUP,
    _g3_writes,
    _g4_writes,
    env,
)

from depgraph.upload.jobs import KBState, save_state
from depgraph.viewer.app import create_app  # noqa: E402
from depgraph.viewer.settings import Settings  # noqa: E402

UPLOAD = "/api/uploads"
BASE = "http://127.0.0.1:8765"  # the upload routes answer only a loopback Host


class NoGraph:
    """The viewer's graph repository is not used by these tests."""


@pytest.fixture
def api(env, tmp_path: Path):  # type: ignore[no-untyped-def]
    svc, runner = env
    app = create_app(Settings(static_dir=tmp_path / "none"), repository=NoGraph(), upload_service=svc)  # type: ignore[arg-type]
    with TestClient(app, base_url=BASE) as client:
        yield client, svc, runner, app.state.upload_worker


def draft(client: TestClient, files: dict[str, tuple[str, str]]) -> str:
    job_id: str = client.post(UPLOAD).json()["job_id"]
    for i, (dest, (text, kind)) in enumerate(files.items(), 1):
        fid = f"f{i}"
        r = client.put(f"{UPLOAD}/{job_id}/files/{fid}", params={"filename": dest.rsplit("/", 1)[-1]},
                       content=text.encode())  # fmt: skip
        assert r.status_code == 200, r.text
        r = client.patch(f"{UPLOAD}/{job_id}/files/{fid}", json={"upload_as": kind, "dest_path": dest})
        assert r.status_code == 200, r.text
    return job_id


def confirm(client: TestClient, job_id: str) -> dict[str, Any]:
    """The commit body of a person who read the plan's reviews."""
    plan = client.get(f"{UPLOAD}/{job_id}").json()["plan"]
    return {"reason": "test", "reviews": [f"{r['file_id'] or 'job'}:{r['rule']}" for r in plan["reviews"]]}


def test_capabilities_and_kb_reads(api):  # type: ignore[no-untyped-def]
    client, svc, _, _ = api
    cap = client.get("/api/capabilities").json()
    assert cap["uploads"] is True and cap["kb_state"] == "in_sync" and cap["limits"]["max_files"] == 50
    tree = client.get("/api/kb/tree").json()
    assert [d["path"] for d in tree] == ["README.md", "guide/deploy.md", SETUP]
    assert all(d["version"] == 1 and len(d["sha256"]) == 64 for d in tree)
    versions = client.get("/api/kb/versions", params={"doc_path": SETUP}).json()
    assert [(v["order"], v["upload_as"]) for v in versions] == [(1, "initial")]
    assert client.get("/api/kb/versions", params={"doc_path": "nope.md"}).status_code == 404
    (svc.cfg.corpus_dir / "manifest.json").unlink()  # as while an upload's G0 rewrites the corpus
    assert client.get("/api/kb/tree").json() == tree
    assert client.get("/api/kb/versions", params={"doc_path": SETUP}).json() == versions


def test_depends_gap_names_each_reason(api):  # type: ignore[no-untyped-def]
    _, svc, _, _ = api
    edges = svc.cfg.layout.edges_depends_cross
    edges.unlink(missing_ok=True)
    svc.cfg.layout.edges_depends_within.unlink(missing_ok=True)
    assert "not been computed" in svc.depends_gap()
    edges.write_text("")
    assert svc.depends_gap() is None
    for state, pending, text in (
        ("updating", [], "running"),
        ("stale", [], "failed"),
        ("depends_pending", ["a"], "1 "),
    ):
        save_state(svc.kb, KBState(kb_state=state, pending_sections=pending))
        assert text in svc.depends_gap()


def test_upload_through_the_api(api):  # type: ignore[no-untyped-def]
    client, svc, runner, worker = api
    job_id = draft(
        client, {SETUP: (NEW_SETUP, "existing_knowledge_update"), "guide/scale.md": (NEW_PAGE, "new_knowledge")}
    )
    plan = client.post(f"{UPLOAD}/{job_id}/plan").json()
    assert plan["status"] == "planned" and plan["plan"]["documents_new"] == ["guide/scale.md"]

    r = client.post(f"{UPLOAD}/{job_id}/commit")
    assert r.status_code == 409 and "confirm" in r.json()["detail"]  # NEW_SETUP drops most of the page
    stale = {"reason": "test", "reviews": ["f1:R3"]}  # another tab planned again: not what this client showed
    assert client.post(f"{UPLOAD}/{job_id}/commit", json=stale).status_code == 409
    r = client.post(f"{UPLOAD}/{job_id}/commit", json=confirm(client, job_id))
    assert r.status_code == 202 and r.json()["status"] in ("queued", "running", "succeeded")
    worker.wait()
    job = client.get(f"{UPLOAD}/{job_id}").json()
    assert job["status"] == "succeeded" and runner.calls == ["g0", "g1", "g2", "g5"]
    caps = client.get("/api/capabilities").json()
    assert caps["kb_state"] == "depends_pending" and caps["docs_dir"] == "docs"  # the form shows it before the path
    assert "wait for the DEPENDS round" in (client.app.state.depends_gap() or "")  # RT-03
    assert [v["order"] for v in client.get("/api/kb/versions", params={"doc_path": SETUP}).json()] == [1, 2]
    assert client.get(UPLOAD, params={"limit": 5}).json()[0]["job_id"] == job_id

    assert client.post(f"{UPLOAD}/{job_id}/rollback").status_code == 202
    worker.wait()
    assert client.get(f"{UPLOAD}/{job_id}").json()["status"] == "rolled_back"
    assert client.get("/api/capabilities").json()["kb_state"] == "in_sync"


def test_draft_edits_cancel_and_error_codes(api):  # type: ignore[no-untyped-def]
    client, svc, _, _ = api
    job_id = draft(client, {"a.md": ("# A\n", "new_knowledge"), "b.md": ("# B\n", "new_knowledge")})
    job = client.delete(f"{UPLOAD}/{job_id}/files/f2").json()
    assert [f["file_id"] for f in job["files"]] == ["f1"]
    assert client.delete(f"{UPLOAD}/{job_id}/files/f2").status_code == 404

    bad = [
        (client.get(f"{UPLOAD}/20990101T000000Z-0001"), 404),
        (client.get(f"{UPLOAD}/..%2Fx"), 404),
        (client.patch(f"{UPLOAD}/{job_id}/files/f1", json={"upload_as": "initial"}), 422),
        (client.patch(f"{UPLOAD}/{job_id}/files/f1", json={"dest_path": "../x.md"}), 422),
        (client.patch(f"{UPLOAD}/{job_id}/files/f1", json={"colour": "red"}), 422),
        (client.put(f"{UPLOAD}/{job_id}/files/f3", params={"filename": "x.pdf"}, content=b"%PDF"), 415),
        (client.put(f"{UPLOAD}/{job_id}/files/f3", params={"filename": "x.md"}, content=b"\xff\xfe\x00bad"), 415),
        (
            client.put(
                f"{UPLOAD}/{job_id}/files/f3", params={"filename": "x.md"}, content=b"x" * (5 * 1024 * 1024 + 1)
            ),
            413,
        ),  # fmt: skip
        (client.post(f"{UPLOAD}/{job_id}/commit"), 409),  # not planned
        (client.post(f"{UPLOAD}/{job_id}/retry"), 409),
        (client.post(f"{UPLOAD}/{job_id}/rollback"), 409),
        (client.post(f"{UPLOAD}/{job_id}/decision", json={"choice": "load"}), 409),
        (client.post(f"{UPLOAD}/{job_id}/decision", json={"choice": "maybe"}), 422),
    ]
    for r, status in bad:
        assert r.status_code == status, (r.request.url, r.status_code, r.text)
        assert "detail" in r.json()
    assert client.post(f"{UPLOAD}/{job_id}/cancel").json()["status"] == "cancelled"
    assert client.post(f"{UPLOAD}/{job_id}/cancel").status_code == 409


def test_limits_are_checked_while_the_body_streams(api):  # type: ignore[no-untyped-def]
    client, *_ = api
    job_id = client.post(UPLOAD).json()["job_id"]

    def chunks() -> Any:
        for _ in range(7):
            yield b"x" * (1024 * 1024)

    r = client.put(f"{UPLOAD}/{job_id}/files/f1", params={"filename": "big.md"}, content=chunks())
    assert r.status_code == 413


def test_depends_round_and_decision(api):  # type: ignore[no-untyped-def]
    client, svc, runner, worker = api
    runner.effects = {"g3": _g3_writes(svc, [], 0), "g4": _g4_writes(svc, [], 0.0)}
    runner.fail("g4", 4)
    r = client.post("/api/kb/depends")
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    worker.wait()
    job = client.get(f"{UPLOAD}/{job_id}").json()
    assert job["status"] == "needs_decision" and job["decision"]["threshold"] == 0.1
    assert client.post(UPLOAD).status_code == 409  # the knowledge base waits for the decision
    assert client.post(f"{UPLOAD}/{job_id}/decision", json={"choice": "load"}).status_code == 202
    worker.wait()
    assert client.get(f"{UPLOAD}/{job_id}").json()["status"] == "succeeded"


def test_a_second_job_is_refused_while_one_runs(api):  # type: ignore[no-untyped-def]
    client, svc, runner, worker = api
    import threading

    gate = threading.Event()
    runner.effects = {"g2": lambda: gate.wait(10)}
    first = draft(client, {"guide/scale.md": (NEW_PAGE, "new_knowledge")})
    client.post(f"{UPLOAD}/{first}/plan")
    second = draft(client, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    client.post(f"{UPLOAD}/{second}/plan")
    assert client.post(f"{UPLOAD}/{first}/commit").status_code == 202
    try:
        assert client.post("/api/kb/depends").status_code == 409
        assert client.post(f"{UPLOAD}/{first}/rollback").status_code == 409
        assert client.post(f"{UPLOAD}/{second}/commit").status_code == 409
        assert client.get(f"{UPLOAD}/{second}").json()["status"] == "planned"  # not queued with nobody to run it
    finally:
        gate.set()
    worker.wait()
    assert client.get(f"{UPLOAD}/{first}").json()["status"] == "succeeded"


@pytest.mark.parametrize(
    ("headers", "why"),
    [
        ({"origin": "https://evil.example"}, "origin"),
        ({"origin": "null"}, "origin"),
        ({"host": "evil.example:8765", "origin": "http://evil.example:8765"}, "host"),  # DNS rebinding
        ({"sec-fetch-site": "cross-site"}, "cross-site"),
    ],
)
def test_requests_from_other_sites_are_refused(api, headers: dict[str, str], why: str):  # type: ignore[no-untyped-def]
    client, svc, *_ = api
    r = client.post("/api/kb/depends", headers=headers)
    assert r.status_code == 403 and why in r.json()["detail"]
    assert svc.jobs() == []  # nothing was created


def test_same_site_requests_pass(api):  # type: ignore[no-untyped-def]
    client, *_ = api
    for headers in ({"origin": BASE}, {"host": "localhost:5173", "origin": "http://localhost:5173"},
                    {"host": "[::1]:8765"}, {"sec-fetch-site": "same-origin"}):  # fmt: skip
        assert client.post(UPLOAD, headers=headers).status_code == 201, headers
    # a cross-origin GET of a read route still needs a loopback Host
    assert client.get("/api/kb/tree", headers={"host": "evil.example"}).status_code == 403


# ---------------------------------------------------------------- when the routes are attached


def _routes(app: Any) -> set[str]:
    """{"/api/uploads"} when the upload routes answer, else an empty set."""
    with TestClient(app, base_url=BASE) as c:
        return {"/api/uploads"} if c.get("/api/uploads").status_code == 200 else set()


def test_routes_attach_only_with_config_enabled_and_loopback(env, tmp_path: Path, make_config, caplog):  # type: ignore[no-untyped-def]
    svc, _ = env
    static = tmp_path / "none"
    plain = create_app(Settings(static_dir=static), repository=NoGraph())  # type: ignore[arg-type]
    assert "/api/uploads" not in _routes(plain)
    with TestClient(plain, base_url=BASE) as c:
        assert c.get("/api/capabilities").json() == {"max_nodes": 2000, "uploads": False, "limits": None,
                                                     "kb_state": None, "pending_sections": 0, "run_id": None,
                                                     "docs_dir": None}  # fmt: skip

    on = create_app(Settings(static_dir=static, upload_config=svc.cfg.config_file), repository=NoGraph())  # type: ignore[arg-type]
    assert "/api/uploads" in _routes(on)

    wide = Settings(static_dir=static, host="0.0.0.0", upload_config=svc.cfg.config_file)  # noqa: S104
    assert "/api/uploads" not in _routes(create_app(wide, repository=NoGraph()))  # type: ignore[arg-type]
    assert "not loopback" in caplog.text

    off = make_config(dataset={"root": str(svc.cfg.dataset.root)})
    disabled = create_app(Settings(static_dir=static, upload_config=off.config_file), repository=NoGraph())  # type: ignore[arg-type]
    assert "/api/uploads" not in _routes(disabled)


def test_settings_read_the_upload_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("DEPGRAPH_VIZ_UPLOAD_CONFIG", "config/other.yaml")
    assert Settings.from_env().upload_config == Path("config/other.yaml")
    monkeypatch.setenv("DEPGRAPH_VIZ_UPLOAD_CONFIG", "")  # set but empty: off
    assert Settings.from_env().upload_config is None
    monkeypatch.delenv("DEPGRAPH_VIZ_UPLOAD_CONFIG")
    monkeypatch.chdir(tmp_path)  # unset, no config/data.yaml here: off
    assert Settings.from_env().upload_config is None
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "data.yaml").write_text("")  # unset, and it exists: the default
    assert Settings.from_env().upload_config == Path("config/data.yaml")


def test_override_a_flagged_file_through_the_api(api):  # type: ignore[no-untyped-def]
    """A flagged file commits only after a person overrides it with a reason; same guard as uploads."""
    client, svc, _, worker = api
    fake = "qa.person" + "@" + "example.org"
    job_id = draft(client, {SETUP: (NEW_SETUP + f"\nContact {fake}.\n", "existing_knowledge_update")})
    client.post(f"{UPLOAD}/{job_id}/plan")
    r = client.post(f"{UPLOAD}/{job_id}/commit")
    assert r.status_code == 422 and "override" in r.json()["detail"] and fake not in r.json()["detail"]
    assert client.get(f"{UPLOAD}/{job_id}").json()["status"] == "cancelled"  # its copies are removed (QA-020)
    job_id = draft(client, {SETUP: (NEW_SETUP + f"\nContact {fake}.\n", "existing_knowledge_update")})
    client.post(f"{UPLOAD}/{job_id}/plan")
    url = f"{UPLOAD}/{job_id}/files/f1/override"
    assert client.post(url, json={"reason": ""}).status_code == 422
    assert client.post(url, json={"reason": "x"}, headers={"origin": "https://evil.example"}).status_code == 403
    r = client.post(url, json={"reason": f"{fake} is our public mailbox"})  # the reason is kept and loaded too
    assert r.status_code == 422 and "email_address" in r.json()["detail"] and fake not in r.json()["detail"]
    f = client.post(url, json={"reason": "a shared team mailbox"}).json()
    assert f["override"]["kinds"] == ["email_address"] and f["override"]["reason"] == "a shared team mailbox"
    assert client.post(f"{UPLOAD}/{job_id}/plan").status_code == 200
    assert client.post(f"{UPLOAD}/{job_id}/commit", json=confirm(client, job_id)).status_code == 202
    worker.wait()
    assert client.get(f"{UPLOAD}/{job_id}").json()["status"] == "succeeded"
    v2 = client.get("/api/kb/versions", params={"doc_path": SETUP}).json()[-1]
    assert "a shared team mailbox" in v2["note"] and "email_address" in v2["note"]


def test_delete_a_page_through_the_api(api):  # type: ignore[no-untyped-def]
    """A delete entry is added, planned with its broken links, and removed again; same guard."""
    client, svc, _, worker = api
    job_id = client.post(UPLOAD).json()["job_id"]
    url = f"{UPLOAD}/{job_id}/deletes"
    assert client.post(url, json={"dest_path": SETUP, "reason": ""}).status_code == 422
    assert (
        client.post(
            url, json={"dest_path": SETUP, "reason": "x"}, headers={"origin": "https://evil.example"}
        ).status_code
        == 403
    )
    r = client.post(url, json={"dest_path": SETUP, "reason": "asked by qa.person" + "@" + "example.org"})
    assert r.status_code == 422 and "email_address" in r.json()["detail"]
    job = client.post(url, json={"dest_path": SETUP, "reason": "obsolete"}).json()
    assert job["deletes"] == [{"dest_path": SETUP, "reason": "obsolete", "replaced_by": None}]
    plan = client.post(f"{UPLOAD}/{job_id}/plan").json()["plan"]
    assert plan["deletes"][0]["links_broken"]
    assert client.delete(url, params={"path": SETUP}).json()["deletes"] == []

"""HTTP routes of the upload (docs/upload_plan.md 4.8), attached to the viewer's FastAPI app by `attach`.

The only module of depgraph_upload that imports fastapi. Requests that change files or run stages call the same
UploadService methods as the CLI. Work that runs stages (commit, the DEPENDS round, retry, rollback, decision) goes
to one worker thread, so at most one job runs at a time in this server; the request returns 202 with the job as it
is when queued, and the client follows it with GET /api/uploads/{job_id}.

Errors: UploadRejected becomes its own status (404, 409, 413, 415, 422, 503) with `{"detail": "..."}`.

Requests from other sites: binding to loopback does not stop a web page in the user's browser from sending a
request to 127.0.0.1, and a POST without a body needs no CORS preflight. So every upload route refuses (403) a
request whose Host is not a loopback name (DNS rebinding), whose Origin is not that same host, or that the browser
marks `Sec-Fetch-Site: cross-site`.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from depgraph.core.config import load_config
from depgraph.core.errors import DepgraphError
from depgraph.shared.schemas import UploadAs
from depgraph_upload.jobs import Job
from depgraph_upload.service import MB, StageFailed, UploadService
from depgraph_upload.store import UploadRejected

log = logging.getLogger("depgraph_upload")

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
GUARDED_PREFIXES = ("/api/uploads", "/api/kb")
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class FileSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upload_as: UploadAs | None = None
    dest_path: str | None = None
    note: str | None = None
    base_version: int | None = Field(default=None, ge=1)


class Confirm(BaseModel):
    """The plan's reviews as the client showed them, and why the person goes ahead (decision 120)."""

    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)
    reviews: list[str] = Field(max_length=1000)


class Override(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


class Delete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dest_path: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=1, max_length=2000)
    replaced_by: str | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["load", "rollback"]


class Worker:
    """One thread that runs queued work in order; errors are written into the job by the service, and logged."""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, Callable[[], Any]]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.active: str | None = None  # job id being worked on

    def busy(self) -> bool:
        return self.active is not None or not self._queue.empty()

    def submit(self, prepare: Callable[[], Job], work: Callable[[Job], Any]) -> Job:
        """Run `prepare` (which queues the job) and hand `work` to the thread, both while holding the worker, so a
        second request is refused before it changes any job: a job is never left queued with nobody to run it."""
        with self._lock:
            if self.busy():
                raise UploadRejected(f"job {self.active or 'another job'} is running; wait for it", status=409)
            job = prepare()  # may raise: nothing is taken then
            self.active = job.job_id  # taken before the thread starts, so a second request is refused at once
            self._queue.put((job.job_id, lambda: work(job)))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="depgraph-upload", daemon=True)
                self._thread.start()
            return job

    def _loop(self) -> None:
        while True:
            job_id, work = self._queue.get()
            self.active = job_id
            try:
                work()
            except StageFailed as e:
                log.warning("job %s stopped at %s: %s", job_id, e.job.step, e.job.error)
            except Exception:  # noqa: BLE001 - the thread must live on; the job file says what happened
                log.exception("job %s: unexpected error", job_id)
            finally:
                self.active = None
                self._queue.task_done()

    def wait(self) -> None:
        """Until the queue is empty (tests)."""
        self._queue.join()


def _job(job: Job) -> dict[str, Any]:
    return job.model_dump(mode="json")


async def _read_limited(request: Request, limit: int) -> bytes:
    """The request body, refused with 413 as soon as it passes `limit` bytes (never read whole first)."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise UploadRejected(f"file is larger than {limit // MB} MB", status=413)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise UploadRejected(f"file is larger than {limit // MB} MB", status=413)
        chunks.append(chunk)
    return b"".join(chunks)


def build_router(svc: UploadService, worker: Worker) -> APIRouter:
    r = APIRouter(prefix="/api")

    def start(prepare: Callable[[], Job], work: Callable[[Job], Any]) -> JSONResponse:
        job = worker.submit(prepare, work)
        return JSONResponse(_job(svc.job(job.job_id)), status_code=202)

    @r.get("/kb/tree")
    def kb_tree() -> list[dict[str, Any]]:
        return svc.tree()

    @r.get("/kb/versions")
    def kb_versions(doc_path: Annotated[str, Query(min_length=1, max_length=1000)]) -> list[dict[str, Any]]:
        return [v.model_dump(mode="json") for v in svc.versions_of(doc_path)]

    @r.post("/kb/depends", status_code=202)
    def kb_depends() -> JSONResponse:
        return start(svc.create_depends, lambda job: svc.run(job.job_id))

    @r.post("/uploads", status_code=201)
    def create_upload() -> dict[str, Any]:
        return _job(svc.create())

    @r.get("/uploads")
    def list_uploads(limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[dict[str, Any]]:
        return [_job(j) for j in svc.jobs(limit)]

    @r.get("/uploads/{job_id}")
    def get_upload(job_id: str) -> dict[str, Any]:
        return _job(svc.job(job_id))

    @r.put("/uploads/{job_id}/files/{file_id}")
    async def put_file(
        job_id: str, file_id: str, request: Request, filename: Annotated[str, Query(min_length=1, max_length=255)]
    ) -> dict[str, Any]:
        data = await _read_limited(request, int(svc.cfg.upload.max_file_mb * MB))
        # off the event loop: hashing, the scan and the match read units.jsonl, and the viewer must keep answering
        f = await run_in_threadpool(svc.add_file, job_id, filename, data, file_id=file_id)
        return f.model_dump(mode="json")

    @r.patch("/uploads/{job_id}/files/{file_id}")
    def patch_file(job_id: str, file_id: str, body: FileSettings) -> dict[str, Any]:
        f = svc.update_file(job_id, file_id, **body.model_dump())
        return f.model_dump(mode="json")

    @r.post("/uploads/{job_id}/files/{file_id}/override")
    def override_file(job_id: str, file_id: str, body: Override) -> dict[str, Any]:
        return svc.override_file(job_id, file_id, body.reason).model_dump(mode="json")

    @r.post("/uploads/{job_id}/deletes")
    def add_delete(job_id: str, body: Delete) -> dict[str, Any]:
        return _job(svc.add_delete(job_id, body.dest_path, body.reason, body.replaced_by))

    @r.delete("/uploads/{job_id}/deletes")
    def remove_delete(job_id: str, path: str) -> dict[str, Any]:
        return _job(svc.remove_delete(job_id, path))

    @r.delete("/uploads/{job_id}/files/{file_id}")
    def delete_file(job_id: str, file_id: str) -> dict[str, Any]:
        return _job(svc.remove_file(job_id, file_id))

    @r.post("/uploads/{job_id}/plan")
    def plan(job_id: str) -> dict[str, Any]:
        return _job(svc.plan(job_id))

    @r.post("/uploads/{job_id}/commit", status_code=202)
    def commit(job_id: str, body: Annotated[Confirm | None, Body()] = None) -> JSONResponse:
        seen = (body.reason, body.reviews) if body else (None, None)
        return start(lambda: svc.commit(job_id, *seen), lambda job: svc.run(job.job_id))

    @r.post("/uploads/{job_id}/cancel")
    def cancel(job_id: str) -> dict[str, Any]:
        return _job(svc.cancel(job_id))

    @r.post("/uploads/{job_id}/retry", status_code=202)
    def retry(job_id: str) -> JSONResponse:
        return start(lambda: svc.check_retry(job_id), lambda job: svc.retry(job.job_id))

    @r.post("/uploads/{job_id}/rollback", status_code=202)
    def rollback(job_id: str) -> JSONResponse:
        return start(lambda: svc.check_rollback(job_id), lambda job: svc.rollback(job.job_id))

    @r.post("/uploads/{job_id}/decision", status_code=202)
    def decision(job_id: str, body: Annotated[Decision, Body()]) -> JSONResponse:
        return start(lambda: svc.check_decide(job_id, body.choice), lambda job: svc.decide(job.job_id, body.choice))

    return r


def capabilities(svc: UploadService) -> Callable[[], dict[str, Any]]:
    """What GET /api/capabilities reports when uploads are on."""

    def read() -> dict[str, Any]:
        lim = svc.cfg.upload
        state = svc.state()
        return {
            "uploads": True,
            "limits": {"max_file_mb": lim.max_file_mb, "max_files": lim.max_files, "max_job_mb": lim.max_job_mb},
            "kb_state": state.kb_state,
            "pending_sections": len(state.pending_sections),
            "run_id": svc.cfg.run_id,
        }

    return read


def service_from_config(path: Path) -> UploadService | None:
    """The service for DEPGRAPH_VIZ_UPLOAD_CONFIG, or None (logged) when that config does not turn uploads on."""
    try:
        cfg = load_config(path)
    except DepgraphError as e:
        log.warning("uploads off: %s", e)
        return None
    if not cfg.upload.enabled:
        log.warning("uploads off: %s has upload.enabled false", path)
        return None
    try:
        return UploadService(cfg)
    except (DepgraphError, ValueError) as e:  # ValueError: a job.json that does not validate (pydantic)
        log.warning("uploads off: %s", e)
        return None


def _host_name(netloc: str) -> str:
    """The host of a `Host` header or an origin's netloc, without port or IPv6 brackets, lower case."""
    return (urlsplit(f"//{netloc}").hostname or "").lower()


def cross_site_reason(request: Request) -> str | None:
    """Why a request to an upload route may come from another site, or None when it comes from this one."""
    host = request.headers.get("host", "")
    if _host_name(host) not in LOOPBACK_HOSTS:
        return f"host {host!r} is not a loopback name"
    if request.headers.get("sec-fetch-site") == "cross-site":
        return "the browser marked the request cross-site"
    origin = request.headers.get("origin")
    if origin is not None and request.method not in SAFE_METHODS:
        parts = urlsplit(origin)
        if parts.scheme not in ("http", "https") or parts.netloc.lower() != host.lower():
            return f"origin {origin!r} is not this server"
    return None


def attach(app: FastAPI, svc: UploadService) -> Worker:
    """Add the upload routes, the UploadRejected handler and the capabilities reader to the viewer app."""
    worker = Worker()

    async def rejected(_: Request, exc: Exception) -> Response:
        status = exc.status if isinstance(exc, UploadRejected) else 422
        return JSONResponse({"detail": str(exc)}, status_code=status)

    async def setup_error(_: Request, exc: Exception) -> Response:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.middleware("http")
    async def same_site_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path.startswith(GUARDED_PREFIXES):
            reason = cross_site_reason(request)
            if reason is not None:
                log.warning("refused %s %s: %s", request.method, request.url.path, reason)
                return JSONResponse({"detail": f"refused: {reason}"}, status_code=403)
        return await call_next(request)

    app.add_exception_handler(UploadRejected, rejected)
    app.add_exception_handler(DepgraphError, setup_error)  # e.g. a corpus out of step with docs/
    app.include_router(build_router(svc, worker))
    app.state.upload_capabilities = capabilities(svc)
    app.state.depends_gap = svc.depends_gap
    app.state.upload_run_id = svc.cfg.run_id
    app.state.upload_worker = worker
    if svc.recovered:
        log.warning("jobs interrupted earlier, now failed: %s", ", ".join(svc.recovered))
    return worker

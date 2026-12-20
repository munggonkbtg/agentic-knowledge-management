"""FastAPI application: /api routes, error mapping, security headers and the built frontend (web/dist)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from depgraph.viewer.api import router
from depgraph.viewer.db import Database, DatabaseUnavailable, QueryFailed, open_driver
from depgraph.viewer.repository import GraphRepository, NotFound
from depgraph.viewer.settings import Settings

log = logging.getLogger("depgraph_viz")

# The page loads scripts and styles only from itself; Cytoscape draws on canvas and sets inline styles; PNG export
# makes a data:/blob: URL. /api/docs (Swagger UI from a CDN) is left without this policy.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'none'"
)
LOOPBACK = ("127.0.0.1", "localhost", "::1")  # uploads write files: never on a host other machines can reach (plan 4.8)


def _attach_uploads(app: FastAPI, cfg: Settings, service: Any) -> None:
    """Add the upload routes when DEPGRAPH_VIZ_UPLOAD_CONFIG (or a test's `service`) asks for them, the host is
    loopback, and the config has upload.enabled. depgraph.upload is imported only then."""
    if service is None and cfg.upload_config is None:
        log.info("uploads off: DEPGRAPH_VIZ_UPLOAD_CONFIG is empty, or unset with no config/data.yaml here")
        return
    if cfg.host not in LOOPBACK:
        log.warning("uploads off: host %s is not loopback (%s)", cfg.host, " or ".join(LOOPBACK))
        return
    from depgraph.upload.api import attach, service_from_config

    svc = service if service is not None else service_from_config(cfg.upload_config)  # type: ignore[arg-type]
    if svc is not None:
        attach(app, svc)
        log.info("uploads on for run %s", svc.cfg.run_id)


def create_app(
    settings: Settings | None = None, repository: GraphRepository | None = None, upload_service: Any = None
) -> FastAPI:
    """The app. With `repository` given (tests), no Neo4j driver is opened; `upload_service` (tests) is an
    UploadService used instead of the one DEPGRAPH_VIZ_UPLOAD_CONFIG names."""
    cfg = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db: Database | None = None
        if repository is None:
            db = Database(open_driver(cfg.env_file), cfg.database)
            app.state.database = db
            app.state.repository = GraphRepository(db, cfg)
        try:
            yield
        finally:
            if db is not None:
                db.close()

    app = FastAPI(
        title="depgraph viewer",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = cfg
    app.state.repository = repository
    app.state.database = None

    def _error(status: int) -> Callable[[Request, Exception], Awaitable[Response]]:
        async def handler(_: Request, exc: Exception) -> Response:
            return JSONResponse({"detail": str(exc)}, status_code=status)

        return handler

    app.add_exception_handler(NotFound, _error(404))
    app.add_exception_handler(DatabaseUnavailable, _error(503))
    app.add_exception_handler(QueryFailed, _error(502))

    if cfg.host in LOOPBACK:  # QA-021 (decision 115): a rebound DNS name must not read the graph of a local viewer

        @app.middleware("http")
        async def loopback_host(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
            host = request.headers.get("host", "")
            if request.url.path.startswith("/api/") and (urlsplit(f"//{host}").hostname or "") not in LOOPBACK:
                log.warning("refused %s %s: host %r is not a loopback name", request.method, request.url.path, host)
                return JSONResponse({"detail": f"refused: host {host!r} is not a loopback name"}, status_code=403)
            return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(router)
    app.state.upload_capabilities = None
    app.state.depends_gap = None  # set with the upload routes
    _attach_uploads(app, cfg, upload_service)

    if cfg.static_dir.is_dir():
        app.mount("/", StaticFiles(directory=cfg.static_dir, html=True), name="web")
    else:
        log.warning("frontend not built (%s missing): only /api is served; see viz/README.md", cfg.static_dir)
    return app

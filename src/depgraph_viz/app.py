"""FastAPI application: /api routes, error mapping, security headers and the built frontend (web/dist)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from depgraph_viz.api import router
from depgraph_viz.db import Database, DatabaseUnavailable, QueryFailed, open_driver
from depgraph_viz.repository import GraphRepository, NotFound
from depgraph_viz.settings import Settings

log = logging.getLogger("depgraph_viz")

# The page loads scripts and styles only from itself; Cytoscape draws on canvas and sets inline styles; PNG export
# makes a data:/blob: URL. /api/docs (Swagger UI from a CDN) is left without this policy. vercel.json repeats it for
# the files Vercel's CDN serves (a test keeps the two equal).
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'none'"
)


def create_app(settings: Settings | None = None, repository: GraphRepository | None = None) -> FastAPI:
    """The app. With `repository` given (tests), no Neo4j driver is opened."""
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

    if cfg.static_dir.is_dir():
        app.mount("/", StaticFiles(directory=cfg.static_dir, html=True), name="web")
    else:
        log.warning("frontend not built (%s missing): only /api is served; see viz/README.md", cfg.static_dir)
    return app

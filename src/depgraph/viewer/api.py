"""HTTP routes under /api. Thin: validate input, call GraphRepository, return models.
Errors from the repository (NotFound, DatabaseUnavailable, QueryFailed) become 404 / 503 / 502 in app.py.

Node ids hold `/` and `#` (`content/en/docs/...md#_intro`), so they travel as the `node_id` query parameter, not as
a path segment.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from depgraph.viewer.models import (
    Capabilities,
    Dependents,
    GraphPayload,
    Health,
    NodeDetail,
    RunInfo,
    SchemaInfo,
    SearchHit,
)
from depgraph.viewer.queries import InvalidFilter, overview_labels, validate_labels, validate_types
from depgraph.viewer.repository import Direction, GraphRepository
from depgraph.viewer.settings import Settings

router = APIRouter(prefix="/api")

NEIGHBOURS_DEFAULT_LIMIT = 50

RunId = Annotated[str, Query(min_length=1, max_length=200, description="run_id of the graph (G5)")]
NodeId = Annotated[str, Query(min_length=1, max_length=1000)]
Types = Annotated[list[str] | None, Query(description="relationship types; all when omitted")]
Labels = Annotated[
    list[str] | None, Query(description="node labels; all when omitted (/api/graph: Document and Section)")
]
Limit = Annotated[int | None, Query(ge=1)]


def get_repo(request: Request) -> GraphRepository:
    repo: GraphRepository | None = getattr(request.app.state, "repository", None)
    if repo is None:
        raise HTTPException(503, "Neo4j is not configured")
    return repo


def get_settings(request: Request) -> Settings:
    s: Settings = request.app.state.settings
    return s


Repo = Annotated[GraphRepository, Depends(get_repo)]
Cfg = Annotated[Settings, Depends(get_settings)]


def _filters(labels: list[str] | None, types: list[str] | None) -> tuple[list[str], list[str]]:
    try:
        return validate_labels(labels), validate_types(types)
    except InvalidFilter as e:
        raise HTTPException(422, str(e)) from None


def _limit(limit: int | None, default: int, cfg: Settings) -> int:
    n = min(default, cfg.max_nodes) if limit is None else limit
    if n > cfg.max_nodes:
        raise HTTPException(422, f"limit must be at most {cfg.max_nodes}")
    return n


@router.get("/health", response_model=Health)
def health(request: Request) -> Health:
    db = getattr(request.app.state, "database", None)
    ok = bool(db is not None and db.ping())
    return Health(status="ok" if ok else "degraded", neo4j=ok)


@router.get("/capabilities", response_model=Capabilities)
def capabilities(request: Request, cfg: Cfg) -> Capabilities:
    """Always answers: the node limit, whether uploads are on and, if so, their limits and the knowledge base state."""
    read = getattr(request.app.state, "upload_capabilities", None)
    uploads = read() if read is not None else {"uploads": False}
    return Capabilities.model_validate({**uploads, "max_nodes": cfg.max_nodes})


@router.get("/runs", response_model=list[RunInfo])
def runs(repo: Repo) -> list[RunInfo]:
    return repo.runs()


@router.get("/schema", response_model=SchemaInfo)
def schema(repo: Repo, run_id: RunId) -> SchemaInfo:
    return repo.schema(run_id)


@router.get("/graph", response_model=GraphPayload)
def graph(
    repo: Repo, cfg: Cfg, run_id: RunId, labels: Labels = None, types: Types = None, limit: Limit = None
) -> GraphPayload:
    ls, ts = _filters(labels, types)
    ls = overview_labels(labels)  # validated above
    return repo.overview(run_id, ls, ts, _limit(limit, cfg.overview_limit, cfg))


@router.get("/search", response_model=list[SearchHit])
def search(
    repo: Repo,
    run_id: RunId,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[SearchHit]:
    return repo.search(run_id, q.strip(), limit)


@router.get("/node", response_model=NodeDetail)
def node(repo: Repo, run_id: RunId, node_id: NodeId) -> NodeDetail:
    return repo.node(run_id, node_id)


@router.get("/neighbours", response_model=GraphPayload)
def neighbours(
    repo: Repo,
    cfg: Cfg,
    run_id: RunId,
    node_id: NodeId,
    labels: Labels = None,
    types: Types = None,
    direction: Direction = "both",
    limit: Limit = None,
) -> GraphPayload:
    ls, ts = _filters(labels, types)
    return repo.neighbours(run_id, node_id, ls, ts, direction, _limit(limit, NEIGHBOURS_DEFAULT_LIMIT, cfg))


@router.get("/dependents", response_model=Dependents)
def dependents(request: Request, repo: Repo, run_id: RunId, node_id: NodeId) -> Dependents:
    read = request.app.state.depends_gap
    if read is None or request.app.state.upload_run_id != run_id:
        complete, reason = None, "this server does not track the state of this run"
    else:  # read before the graph, so that a round that ends in between is reported as not complete
        reason = read()
        complete = reason is None
    return repo.dependents(run_id, node_id).model_copy(update={"complete": complete, "reason": reason})

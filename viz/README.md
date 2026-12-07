# Graph viewer

An interactive web viewer for the graphs that G5 loads into Neo4j: one run at a time, read-only.

- zoom (wheel, `+` / `−`), pan (drag the background), drag nodes
- colours per node label (Document, Section) and relationship type (CONTAINS, REFERENCES, RELATED, DEPENDS); the
  filter list is the legend
- click a node or relationship for its properties; DEPENDS shows the evidence quotes and reason
- search by heading, node id or text; picking a result adds the node with its neighbours and focuses it
- double-click a node (or **Expand**) to add its neighbours; **Dependents** highlights what depends on a section
  (1 and 2 DEPENDS hops); **Hide** removes a node from the screen
- layout picker: Force (default), Hierarchical (dagre along CONTAINS), Concentric, Circle, Grid; the choice is kept
  in the browser
- fit, re-layout, reset to overview, PNG export; the menu button shows / hides the sidebar; light / dark follows the
  system; usable down to phone width

Decision: `docs/decisions.md` #64.

## Architecture

```
Browser ── React + Cytoscape.js (web/)
   │  GET /api/*  JSON only: no credentials and no Cypher reach the browser
   ▼
FastAPI ── src/depgraph_viz/        one Neo4j driver per process, READ routing
   │  fixed, parameterised Cypher (queries.py), always scoped by $run_id
   ▼
Neo4j (Aura) ── the graph G5 loaded (:DGNode:Document / :DGNode:Section, run_id on everything)
```

| backend module | role |
| --- | --- |
| `settings.py` | `DEPGRAPH_VIZ_*` environment variables |
| `db.py` | driver from `.env` (`depgraph.shared.neo4j_store.load_credentials`), read queries, error mapping |
| `queries.py` | every Cypher query; filter validation against the schema |
| `repository.py` | `GraphRepository`: runs, schema, overview, search, node, neighbours, dependents |
| `serialize.py` / `models.py` | rows → pydantic response models (mirrored in `web/src/api/types.ts`) |
| `api.py` / `app.py` | routes, error mapping (404 / 502 / 503), security headers, serves `web/dist` |

| frontend | role |
| --- | --- |
| `src/api/` | typed fetch client and types |
| `src/graph/GraphCanvas.tsx` | Cytoscape canvas: incremental add, filters, highlight |
| `src/graph/layouts.ts` | the five layouts and their spacing (edge length per relationship type) |
| `src/graph/merge.ts` | graph state: merge payloads without duplicates (unit-tested) |
| `src/graph/style.ts` | colours (Okabe-Ito, colour-blind safe) and canvas style |
| `src/components/` | search, filters / legend, details panel, toolbar |

### Technology choices

| choice | why |
| --- | --- |
| FastAPI + pydantic | same language as the pipeline; reuses its Neo4j credential reader and schema constants; typed OpenAPI at `/api/docs` |
| official `neo4j` driver | already a dependency; pooling, parameters, routing |
| React + TypeScript + Vite | typed UI, fast dev server, one static bundle that FastAPI serves |
| Cytoscape.js + fcose / dagre | canvas renderer for thousands of elements; zoom / pan / drag built in; style by data selectors; incremental layout |
| TanStack Query | caching, cancellation and retry for API calls |
| plain CSS variables | no UI kit to keep up to date; light / dark and responsive layout in one file |

## API

All `GET`, JSON. Every endpoint except `/runs` and `/health` needs `run_id`. Node ids contain `/` and `#`, so they
are the `node_id` query parameter. OpenAPI: `http://127.0.0.1:8765/api/docs`.

| endpoint | returns |
| --- | --- |
| `/api/health` | `{"status": "ok" \| "degraded", "neo4j": bool}` |
| `/api/runs` | run ids with node counts |
| `/api/schema?run_id=` | node count per label, relationship count per type |
| `/api/graph?run_id=&labels=&types=&limit=` | overview: the whole run if it has ≤ `limit` nodes (default 300), else its Documents; `truncated`, `total_nodes` |
| `/api/search?run_id=&q=&limit=` | nodes whose heading, id or text contains `q` (case-insensitive), headings first |
| `/api/node?run_id=&node_id=` | all properties (full text) and relationship count per type |
| `/api/neighbours?run_id=&node_id=&types=&labels=&direction=out\|in\|both&limit=` | the node, up to `limit` (default 50) neighbours and the edges among them |
| `/api/dependents?run_id=&node_id=` | sections that DEPENDS on the node directly and in two hops, with their subgraph |

`types` and `labels` repeat (`types=CONTAINS&types=DEPENDS`); unknown values are a 422.

## Install

Requirements: the pipeline's Python setup (`uv`), Node.js 20.19+ or 22.12+, and a run loaded by G5.

```
uv sync --extra viz            # add --extra embed if you also run G2 / G4 in this environment
cd web
npm ci
npm run build                  # writes web/dist, which the server serves at /
cd ..
```

## Configure

Neo4j credentials come from the repository's `.env`, the same keys G5 uses (see `.env.example`):
`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`. Nothing else is required. Optional environment variables:

| variable | default | meaning |
| --- | --- | --- |
| `DEPGRAPH_VIZ_HOST` | `127.0.0.1` | bind address |
| `DEPGRAPH_VIZ_PORT` | `8765` | port (8000 is the LLM server's in `config/*.yaml`) |
| `DEPGRAPH_VIZ_ENV_FILE` | `.env` | file with the Neo4j credentials |
| `DEPGRAPH_VIZ_DATABASE` | server default | Neo4j database name |
| `DEPGRAPH_VIZ_STATIC_DIR` | `web/dist` | built frontend |
| `DEPGRAPH_VIZ_OVERVIEW_LIMIT` | `300` | node cap of the overview |
| `DEPGRAPH_VIZ_MAX_NODES` | `2000` | largest `limit` any request may ask for |
| `DEPGRAPH_VIZ_MAX_EDGES` | `5000` | edges returned with one node set |
| `DEPGRAPH_VIZ_PREVIEW_CHARS` | `280` | section text sent with graph nodes |

## Run

From the repository root:

```
uv run depgraph-viz            # http://127.0.0.1:8765
```

It stops with exit code 2 and a `STOP:` line when a Neo4j key is missing from `.env`.

Frontend development with hot reload (two terminals):

```
uv run depgraph-viz            # API on :8765
cd web && npm run dev          # UI on http://localhost:5173, /api proxied to :8765
```

## Test

```
uv run pytest tests/test_viz.py      # queries, serialisation, repository, API (no Neo4j needed)
uv run ruff check src tests && uv run mypy
cd web && npm run typecheck && npm test && npm run build
```

## Security notes

- Credentials are read on the server only; they are never logged, returned or sent to the browser.
- Only the fixed queries in `queries.py` run; a test fails if any contains a write clause. User input reaches Neo4j
  only as parameters; relationship types and labels are checked against the schema first.
- READ routing is a hint, not a permission. Before sharing the viewer beyond your machine, connect it with a
  **read-only Neo4j user** (Aura: a user with the `reader` role) in its own env file (`DEPGRAPH_VIZ_ENV_FILE`), put it
  behind authentication (a reverse proxy or your SSO), and only then bind to another address.
- Responses carry `Content-Security-Policy` (scripts and styles only from the app itself), `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`; API responses are `Cache-Control: no-store`.
- Neo4j errors reach the client as a generic 502 / 503; the driver's message stays in the server log.

## Deploy on Vercel

The repository deploys as one Vercel project (decision 65 in `docs/decisions.md`):

| file | role |
| --- | --- |
| `index.py` | entrypoint: the FastAPI `app` (`create_app()` with `src/` on the path) |
| `requirements.txt` | the viewer's runtime packages only, pinned to `uv.lock` |
| `vercel.json` | builds `web/` into `public/` (served by Vercel's CDN), keeps tests and data out of the function, security headers for the static files |

Before the first deploy:

1. **Read-only Neo4j user.** Create a user with the `reader` role (Aura: Security → Users). Never deploy with the G5
   user, which can write.
2. **Access control.** A Vercel deployment is public by default and the viewer has no login of its own. Turn on
   Deployment Protection (Project → Settings → Deployment Protection, Vercel Authentication or SSO) for production
   as well as previews.
3. **Environment variables** (Project → Settings → Environment Variables): `NEO4J_URI`, `NEO4J_USERNAME`,
   `NEO4J_PASSWORD` of the read-only user; optionally `DEPGRAPH_VIZ_DATABASE` and the limits in [Configure](#configure).
   There is no `.env` on Vercel; the viewer reads these from the environment.

Then import the GitHub repository in Vercel with the root directory as the project root (Framework Preset: FastAPI
if it is not detected), or from a terminal: `npx vercel` (preview) and `npx vercel --prod`.

Check the first build log: the Python step must install from `requirements.txt` (four packages). Vercel's docs do
not say which file wins when `pyproject.toml` also exists; if the log shows the pipeline's packages (transformers,
numpy) and the function fails with `No module named 'fastapi'`, report it. After the deploy,
`/api/health` should answer `{"status": "ok", "neo4j": true}`.

Locally, `uv run depgraph-viz` is unchanged. To try the Vercel layout: `npm --prefix web run build:vercel`, then
`uv run --extra viz uvicorn index:app` (the frontend in `public/` is not served this way; on Vercel the CDN serves it).

## Limits

- The overview of a run with more than 300 nodes shows only Documents; search and expand bring in sections.
- Expanding a node adds up to 50 neighbours (a notice says when more exist).
- Edges between a newly expanded node's neighbours and nodes already on screen appear only when they are among the
  expanded set; re-expanding the other node adds them.
- Search scans the run's nodes with `CONTAINS` (fine for thousands of nodes). For much larger graphs, add a Neo4j
  full-text index and switch `queries.SEARCH` to it.

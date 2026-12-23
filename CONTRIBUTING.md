# Contributing

## Set up

You need Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node.js 20.19+ or 22.12+.

```
uv sync                         # add --extra embed for G2 / G4, --extra viz to run the viewer
cd web && npm ci && cd ..
```

The tests need no GPU, LLM server or Neo4j: they use a scripted HTTP client, a fake Neo4j session and a word-count
tokenizer (`tests/conftest.py`).

## Checks

CI runs these on every push and pull request; run them before you open one:

```
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
cd web && npm run typecheck && npm test && npm run build
```

`uv run pytest -q` leaves out the tests marked `slow` and takes about two minutes. `uv run pytest -q -m slow` runs
them: the upload-decision cases (`tests/regression/decisions/`), the large-document fuzz and the upload state machine,
about thirty minutes. One slow file needs the marker too: `uv run pytest -q -m slow tests/regression/decisions/test_matrix.py`
(without `-m slow` every test in it is deselected). `uv run pytest -q -m "slow or not slow"` runs everything.

The decision cases read `../kms-dataset`. CI runs the slow tests nightly (from `main`) and on request, but has no
`kms-dataset`: there the cases that need it are skipped, so run the full set locally before changing upload rules.

## Code layout

Everything is in one package, `src/depgraph/`. A package may import only the packages listed for it;
`tests/test_architecture.py` enforces this.

| Package | What it holds | May import |
| --- | --- | --- |
| `core` | run config, errors, run-folder file names, file helpers, run records | `core` |
| `ingest` | markdown folders to documents, sections and links | `core` |
| `graph` | node and edge schemas, passages, RELATED criteria, link masking, versions, statistics | `core` |
| `clients` | LLM server, embedding model, Neo4j, environment checks | `core`, `graph` |
| `pipeline` | the `depgraph` command and stages G0-G5 | everything above |
| `upload` | versioned uploads, review gates, purge, rollback | `core`, `ingest`, `graph`, `clients` |
| `viewer` | the read-only graph API and the upload routes | `core`, `clients`, `upload` |

Within `pipeline`, a stage never imports another stage and only `cli.py` imports a stage. `upload` runs the stages as
subprocesses, so it never imports `pipeline`. Only `upload/api.py` and `viewer/` import FastAPI. A stage names a run
file through `cfg.layout` (`core/layout.py`), never as a string.

Tests live in `tests/`, in the folder of the package they test; `tests/regression/` holds the upload and pipeline
regression cases.

## Prompts

`prompts/<name>.md` holds one prompt per purpose. The LLM cache key includes the prompt's name and a hash of the
file, so an edit never reuses old cached answers; say in your pull request that it changes results.

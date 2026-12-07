# agentic-knowledge-management — document dependency graph pilot

Builds a document dependency graph from a folder of raw markdown: `Document` / `Section` nodes and `CONTAINS`,
`REFERENCES`, `RELATED`, `DEPENDS` edges, loaded into Neo4j. The pilot data is the Kubernetes `concepts/` pages in
[kms-dataset](https://github.com/Munggon221133/kms-dataset).

Plan and decisions: [`docs/pilot_plan.md`](docs/pilot_plan.md), [`docs/decisions.md`](docs/decisions.md).

## Usage

### Install

```
git clone https://github.com/Munggon221133/kms-dataset.git      # next to this repo
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed      # torch + sentence-transformers (needed from G2 on)
```

### Configure

1. Pick a run config in `config/` and pass it with `--config` (or set `DEPGRAPH_CONFIG`):

   | config | dataset | use |
   | --- | --- | --- |
   | `config/dev.yaml` | `kms-dataset/kubernetes_test` (6 pods pages) | quick runs |
   | `config/dev_concepts.yaml` | `kms-dataset/kubernetes`, `concepts/**` | dev, full scope |
   | `config/run.yaml` | `kms-dataset/kubernetes`, `concepts/**` | measured run (M3 Pro) |

   The config sets the dataset folder, scope, LLM, embedding model and thresholds. Unknown keys are an error.

2. Copy `.env.example` to `.env` (git-ignored) and fill in:

   ```
   LLM_BASE_URL=http://<host>:8000/v1    # any OpenAI-compatible server (vLLM, llama.cpp, LM Studio)
   LLM_MODEL=<name listed by GET <base_url>/models>
   LLM_API_KEY=<key>                     # only if the server needs one
   NEO4J_URI=...                         # for G5
   NEO4J_USERNAME=...
   NEO4J_PASSWORD=...
   ```

   `LLM_BASE_URL` / `LLM_MODEL` override `llm.base_url` / `llm.model` from the config. The server's context length
   must be at least 8192.

### Run

Run the stages in order, one at a time:

```
uv run depgraph --config config/dev.yaml check-llm      # LLM reachable and model served?
uv run depgraph --config config/dev.yaml g0             # add --no-env to skip LLM / Neo4j checks
uv run depgraph --config config/dev.yaml g1             # --force rebuilds
uv run depgraph --config config/dev.yaml g2             # --force re-embeds
uv run depgraph --config config/dev.yaml g3
uv run depgraph --config config/dev.yaml g4             # --candidates-only stops before the LLM judgements
uv run depgraph --config config/dev.yaml g5
```

Global options: `--verbose` (debug log: one line per LLM call, each file written), `--debug` (full traceback on error).

Each stage prints a JSON summary on stdout and progress on stderr. Stages are resumable: G1/G2 skip work when their
outputs match their inputs, and every LLM answer is cached in `cache/llm.sqlite`, so a re-run never repeats a call.

| exit code | meaning |
| --- | --- |
| 0 | ok |
| 2 | setup problem or missing input (bad config, missing `.env` keys, earlier stage not run, LLM / Neo4j unreachable) |
| 3 | stop rule: too many parse failures / missing evidence in the first calls (G3/G4), or failed checks (G1, G5) |
| 4 | post-G4 checkpoint not met (< 0.1 cross-document DEPENDS per section) |

Other command: `ingest --dataset <folder> [--out <dir>]` (raw markdown → corpus only). See `uv run depgraph --help`.

## Pipeline stages (G0–G5)

```
dataset folder → G0 corpus → G1 structure → G2 RELATED → G3 DEPENDS (within) → G4 DEPENDS (across) → G5 Neo4j
```

Every stage reads the previous stages' files from `output/<run_id>/` and writes its own files plus
`stats/<stage>.json` there. Run records go to `runs/<run_id>/config.json`.

| stage | what it does | input | main output (`output/<run_id>/`) |
| --- | --- | --- | --- |
| **G0** corpus | ingests the raw markdown (read-only), counts sections and tokens, checks LLM / tokenizer / Neo4j | `dataset.root` (`docs/**/*.md`, `dataset.yaml`) | `corpus/documents.jsonl`, `units.jsonl`, `edges.jsonl` |
| **G1** structure | Document / Section nodes of the scope; `CONTAINS`; links lifted to section-level `REFERENCES`; holdout links removed | `corpus/`, optional `dataset.holdout` | `nodes.jsonl`, `edges_structural.jsonl`, `edges_out_of_scope.jsonl` |
| **G2** RELATED | embeds every section with e5; keeps pairs by cosine threshold or top-k neighbours | `nodes.jsonl` | `embeddings.npy`, `embeddings_ids.json`, `edges_related.jsonl`, `review/related_sample.csv` |
| **G3** DEPENDS within | asks the LLM, for nearby sections of one document (`depends.window`), whether A depends on B (both directions); keeps an edge only if the answer is yes and both quotes are found in the texts | `nodes.jsonl` | `edges_depends_within.jsonl`, `depends_within_judgements.jsonl`, `depends_within_unsure.jsonl` |
| **G4** DEPENDS across | LLM extracts terms each section defines / uses; matches users to definers in other documents (exact + e5); asks the LLM about each candidate (user → definer), same quote check as G3 | `nodes.jsonl`, `embeddings.npy` | `def_use.jsonl`, `candidates.jsonl`, `edges_depends_cross.jsonl`, `depends_cross_judgements.jsonl` |
| **G5** Neo4j | deletes this `run_id`'s graph, loads nodes and edges in batches (RELATED filtered by `related.load_criterion`), reads counts back and runs checks | all node / edge files, `.env` credentials | Neo4j graph, `stats/g5_neo4j.json` |

Notes:
- G2 and G4 load e5 on the GPU; if the LLM server shares that GPU, stop it for those steps or set
  `embedding.device: cpu`.
- G3 and G4 stop (exit 3) when parse failures or missing evidence exceed `depends.stop_max_rate` after the first
  `depends.stop_check_calls` calls.

## Development

```
uv run pytest          # no LLM server, GPU or Neo4j needed
uv run ruff check . && uv run ruff format .
uv run mypy
```

Code layout: `src/depgraph/` shows the CLI and the six stages; what they build on is in two packages. A stage's own
helpers live in its file.

```
src/depgraph/
  cli.py                         commands; the only place errors become exit codes
  g0_corpus.py ... g5_neo4j.py   one module per stage
  core/                          the foundation (imports only core/)
    config.py  errors.py         run config (YAML + .env), error classes with their exit codes
    layout.py                    every file of a run under output/<run_id>/: the contract between stages
  shared/                        what the stages share (never imports a stage or the CLI)
    files.py  schemas.py         JSON(L) files and hashes; Node / Edge records
    common.py                    stage helpers: nodes, progress, stats files, run record, descriptive statistics
    llm.py  depends.py           LLM client + cache; DEPENDS judgement, quote check, stop rule (G3, G4)
    embedding.py  related.py     e5; RELATED rules (G2, G5)
    neo4j_store.py  envcheck.py  Neo4j; environment checks
    ingest/                      raw markdown -> corpus (G0): dataset folder, markdown parser, Hugo / CommonMark dialects
```

Rules, checked by `tests/test_architecture.py`:
- Only the CLI imports a stage, so a stage never imports another one.
- A stage names a run file through `cfg.layout` (`core/layout.py`), never as a string.
- `core/` imports only `core/`; `shared/files.py`, `schemas.py` and the markdown parser do not import the run config;
  `shared/ingest/` imports only `core/`, `shared/files.py` and itself.

When a stage file outgrows one screen of thought (about 600 lines, with a part that can be tested on its own), it may
become a package `g<N>_<name>/` whose `__init__.py` exports only `run_g<N>`, so one stage still lives in one place.

Prompts live in `prompts/<name>_v<N>.md`: never edit one, copy it to the next version.

# agentic-knowledge-management — document dependency graph pilot

Builds a document dependency graph from a folder of raw markdown: `Document` / `Section` nodes and `CONTAINS`,
`REFERENCES`, `RELATED`, `DEPENDS` edges, loaded into Neo4j. Your own markdown goes in [`data/`](data/README.md)
(`config/data.yaml`). The pilot data is the Kubernetes `concepts/` pages in
[kms-dataset](https://github.com/Munggon221133/kms-dataset).

Plan and decisions: [`docs/pilot_plan.md`](docs/pilot_plan.md), [`docs/decisions.md`](docs/decisions.md).

## Usage

### Install

```
git clone https://github.com/Munggon221133/kms-dataset.git      # next to this repo; only for the K8s configs
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed      # torch + sentence-transformers (needed from G2 on)
```

### Configure

1. Pick a run config in `config/` and pass it with `--config` (or set `DEPGRAPH_CONFIG`):

   | config | dataset | use |
   | --- | --- | --- |
   | `config/data.yaml` | `data/` in this repo (your own markdown) | your own documents |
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

   If G5 stops with `cannot reach NEO4J_URI` on a network whose proxy blocks Bolt (port 7687), use the same host
   with `https://` (`NEO4J_URI=https://<id>.databases.neo4j.io`): G0 and G5 then use Neo4j's HTTP Query API on
   port 443. The graph viewer still needs Bolt.

### Your own markdown (`data/`)

1. Put the `.md` files in `data/docs/` (sub-folders are fine):

   ```
   data/
   ├── dataset.yaml     optional: dialect, scope rules (without it: plain CommonMark, every *.md is a document)
   └── docs/
       ├── intro.md
       └── guide/setup.md
   ```

   A page's id is its path under `docs/` (`guide/setup.md`). Links between pages are relative file links
   (`[Setup](guide/setup.md#install)`). Everything in `data/` except `data/README.md` is git-ignored.
2. Build the graph with `config/data.yaml` (the stages are listed under [Run](#run)):

   ```
   uv run depgraph --config config/data.yaml g0 --no-env
   uv run depgraph --config config/data.yaml g1
   uv run depgraph --config config/data.yaml g2      # then g3, g4, g5 as below
   ```

   G0 reads `data/` again on every run, so after adding or changing files, start again from `g0`.
3. Or upload documents instead of copying them (docs/upload_plan.md): version history, a dry-run, one command per
   round, and rollback. Run `init` once after the first `g0`, then:

   ```
   uv run depgraph-upload --config config/data.yaml init
   uv run depgraph-upload --config config/data.yaml add new.md --as new_knowledge --dir guide
   uv run depgraph-upload --config config/data.yaml plan <job_id>       # dry-run: what would change
   uv run depgraph-upload --config config/data.yaml commit <job_id>     # g0, g1, g2, g5
   uv run depgraph-upload --config config/data.yaml depends             # g3, g4, g5 (LLM server on)
   uv run depgraph-upload --config config/data.yaml rollback <job_id>
   ```

   The same is in the viewer (an **Upload** button) when it runs with `DEPGRAPH_VIZ_UPLOAD_CONFIG=config/data.yaml`;
   see [`viz/README.md`](viz/README.md#uploads). Uploads are on only in `config/data.yaml`.

G0 stops with exit code 2 and a one-line `STOP: dataset ...` message when `data/` or `data/docs/` does not exist,
when `data/docs/` holds no `.md` file, when a file cannot be read (permissions, locked by another program), or when
`dataset.yaml` is invalid. Nothing is written in that case.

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
Every e5 vector (G2 sections, G4 terms) is cached in `cache/embeddings.sqlite`, keyed by model, revision, prefix,
max_tokens and the text: after an upload only new or changed sections are encoded, and G2 / G4 report `cached` and
`embedded` counts in their stats.

| exit code | meaning |
| --- | --- |
| 0 | ok |
| 2 | setup problem or missing input (bad config, missing `.env` keys, earlier stage not run, LLM / Neo4j unreachable) |
| 3 | stop rule: too many parse failures / missing evidence in the first calls (G3/G4), or failed checks (G1, G5) |
| 4 | post-G4 checkpoint not met (< 0.1 cross-document DEPENDS per section) |

Other command: `ingest --dataset <folder> [--out <dir>]` (raw markdown → corpus only). See `uv run depgraph --help`.

### Graph viewer

After G5, explore a run in the browser (read-only; zoom, filter, search, expand, properties on click):

```
uv sync --extra viz
cd web && npm ci && npm run build && cd ..
uv run depgraph-viz            # http://127.0.0.1:8765
```

Setup, API, security notes and deploying on Vercel: [`viz/README.md`](viz/README.md).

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

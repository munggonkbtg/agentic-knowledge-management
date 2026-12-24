# agentic-knowledge-management

Turns a folder of Markdown documents into a graph and loads it into Neo4j. The graph holds documents, sections and
passages, and three kinds of links between them: the links the pages already contain, RELATED edges between sections
with similar text, and DEPENDS edges where one section relies on another.

The work runs in six stages. G0 and G1 read the documents, G2 embeds the sections, G3 and G4 ask an LLM which
sections depend on which, and G5 loads the result into Neo4j.

## Install

```
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed
```

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/). G2 and G4 run the embedding model
(`Qwen/Qwen3-Embedding-8B`) on a GPU: NVIDIA with 20 GB+ VRAM, or Apple Silicon through MPS. The first run downloads
about 16 GB of weights.
The other stages need no GPU.

For the Kubernetes configs (`config/dev.yaml`, `config/run.yaml`) also clone
[kms-dataset](https://github.com/Munggon221133/kms-dataset) next to this repo.

## Configure

Copy `.env.example` to `.env` and fill in:

```
LLM_BASE_URL=http://<host>:8000/v1    # OpenAI-compatible server (vLLM, llama.cpp, LM Studio), for G3 / G4
LLM_MODEL=<model name the server lists>
LLM_API_KEY=<key>                     # only if the server needs one
NEO4J_URI=...                         # for G5
NEO4J_USERNAME=...
NEO4J_PASSWORD=...
```

If G2 or G4 runs out of GPU memory, set `EMBEDDING_BATCH_SIZE=2` in `.env`. If a proxy blocks Bolt (port 7687), use
`NEO4J_URI=https://<id>.databases.neo4j.io` instead.

## Use your own models

Nothing in the code names a provider. Set the models in `.env` (or in the `llm` and `embedding` sections of the config).

**LLM (G3, G4).** Any server with an OpenAI-compatible `/chat/completions` works: set `LLM_BASE_URL`, `LLM_MODEL` and,
if needed, `LLM_API_KEY`. Check it with `uv run depgraph --config config/data.yaml check-llm`.

- Local servers (vLLM, llama.cpp server, LM Studio, Ollama's `/v1`): nothing else to set.
- Hosted APIs that reject fields outside the OpenAI spec: list them in `llm.omit_params` and add what the API wants in
  `llm.extra_body`, for example

  ```yaml
  llm:
    omit_params: [top_k, seed, chat_template_kwargs, reasoning_effort]
    extra_body: {max_completion_tokens: 1024}
  ```

- An API that is not OpenAI-compatible: put a gateway that translates to it in front (no code), or subclass
  `LLMClient` in `src/depgraph/clients/llm.py` and replace `chat_body` and `parse_answer`.

**Embedding model (G2, G4).** Check it with `uv run depgraph --config config/data.yaml check-embedding`.

- A local model that sentence-transformers loads: set `EMBEDDING_MODEL` (and `EMBEDDING_REVISION`).
- An OpenAI-compatible `/embeddings` endpoint (OpenAI, vLLM, TEI, Ollama's `/v1`): set `EMBEDDING_PROVIDER=openai`,
  `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` and, if needed, `EMBEDDING_API_KEY`. Token counts still come from a Hugging
  Face tokenizer: set `EMBEDDING_TOKENIZER` to a repo that has one when the model's name is not such a repo. The
  `embed` extra (torch) is not needed.
- Another API shape: add one `_encode_<name>` function next to `_encode_api` in `src/depgraph/clients/embedding.py`.

**After changing the embedding model**, in the config:

| Setting | Why |
|---|---|
| `embedding.prefix` | The default is the instruction of Qwen3-Embedding. Use your model's own, or `""` |
| `embedding.max_tokens` | Not above what the model accepts (512 for many small models) |
| `embedding.dtype` | `auto` unless the model needs half precision |
| `related.thresholds`, `depends.term_match_min_cosine` | Cosine scales differ between models. Read G2's histogram in `stats/g2_related.json` and set them again. `related.load_criterion: top_k:N` does not depend on the scale |

Then run again from `g0`: token counts and passages come from the embedding tokenizer, G2 and G4 use the vectors. The
vector size changes with the model; vectors are kept in `embeddings.npy` and a cache keyed by model, so nothing in
Neo4j has to be rebuilt by hand and two models never share cached vectors.

## Run on your own documents

1. Put `.md` files in `data/docs/` (sub-folders are fine). Link pages with relative links, e.g.
   `[Setup](guide/setup.md#install)`.
2. Run the stages in order:

   ```
   uv run depgraph --config config/data.yaml g0     # read documents
   uv run depgraph --config config/data.yaml g1     # documents, sections, links
   uv run depgraph --config config/data.yaml g2     # RELATED (embedding, GPU)
   uv run depgraph --config config/data.yaml check-llm   # LLM server reachable and model served? (before g3 / g4)
   uv run depgraph --config config/data.yaml g3     # DEPENDS within a document (LLM)
   uv run depgraph --config config/data.yaml g4     # DEPENDS across documents (LLM + GPU)
   uv run depgraph --config config/data.yaml g5     # load into Neo4j
   ```

   After you add or change files, run again from `g0`. Re-runs are cheap: LLM answers and embeddings are cached.
   `g5` refuses to load RELATED or DEPENDS edges that `g2`-`g4` built from section texts that have changed since.

To run on the Kubernetes pages instead, use `config/dev.yaml` (6 pages, quick) or `config/run.yaml` (full).

Exit codes: `0` ok, `2` setup problem (config, `.env`, earlier stage missing, server unreachable), `3` checks
failed, `4` too few cross-document DEPENDS after G4. Add `--debug` for a full traceback.

### How G3 and G4 judge DEPENDS

G3 pairs each section with its neighbours in the same document; G4 pairs a section that uses a term with the
section in another document that explains it. By default (`depends.mode: pair`) the LLM is asked once per pair
with `prompts/depends_counterfactual.md`. **This is the reference mode.**

`depends.mode: grouped` is **experimental**: it asks once per section A with up to `max_group_tokens` of its
candidate sections B1..BN (`prompts/depends_grouped.md`), then re-asks unclear answers (unsure, missing evidence,
unreadable) pair by pair. Its stop rule counts the answers per B section, with the same limits as pair mode,
before the re-ask; grouped calls whose whole answer was unusable are counted in the stats but do not stop the run.
It needs far fewer calls, but nobody has yet shown it finds the same edges. Measure it first on pairs already judged
in pair mode:

```
uv run depgraph --config config/data.yaml depends-compare --judgements <run>/depends_within_judgements.jsonl --dry-run
uv run depgraph --config config/data.yaml depends-compare --judgements <run>/depends_within_judgements.jsonl
```

The first line only prints the planned calls and tokens; the second calls the LLM and writes a report to
`review/depends_compare/` in the run folder. Edges from a grouped answer carry the method `window+grouped-counterfactual` (G3) or
`def_use+grouped-counterfactual` (G4).

While G3 runs, each judgement is appended to `depends_within_judgements.partial.jsonl`; the file is removed when
G3 finishes and kept if it stops or crashes.

| Key | Default | What it does |
|---|---|---|
| `llm.max_requests_per_minute` | `null` | Start at most this many LLM requests per minute (retries count, cache hits do not). `null`: no limit. |
| `depends.skip_headings` | `[]` | Leave out sections whose own heading matches one of these (case and outer spaces ignored). |
| `depends.mode` | `pair` | `pair` or `grouped` (experimental). |
| `depends.grouped_prompt` | `depends_grouped` | Prompt for grouped calls. |
| `depends.max_group_tokens` | `6000` | Most tokens of B text in one grouped call. |
| `depends.grouped_max_tokens` | `8192` | Answer length for grouped calls (pair calls keep `llm.max_tokens`). |
| `depends.grouped_reask` | `true` | Re-ask unclear grouped answers pair by pair. |

## Upload new versions (optional)

Instead of copying files, upload them with version history and rollback. Run `init` once after the first `g0`:

```
uv run depgraph-upload --config config/data.yaml init
uv run depgraph-upload --config config/data.yaml add new.md --as new_knowledge --dir guide
uv run depgraph-upload --config config/data.yaml plan <job_id>       # dry-run
uv run depgraph-upload --config config/data.yaml commit <job_id>     # runs g0, g1, g2, g5; --confirm "why" if the plan lists reviews
uv run depgraph-upload --config config/data.yaml depends             # runs g3, g4, g5
uv run depgraph-upload --config config/data.yaml rollback <job_id>
```

High-risk changes (much text lost, an older version, links of other pages broken) are listed under `reviews` in the
plan and need `--confirm` with a reason. When you update a page that already has version 2 or later, say which version
you edited: `add page.md --as existing_knowledge_update --dest guide/page.md --base 2`.

`commit` refuses files that look like they hold secrets or personal data.

## Graph viewer

A web page for exploring the graph G5 loaded. It loads the whole run (up to `DEPGRAPH_VIZ_MAX_NODES`; a larger one opens as its
documents and sections, or only its documents) and opens on documents and sections: turn on Passage in the filter to
draw the passages too. The top bar compares what is on screen with the whole run. You can search, select a node to see
its relationships, collapse a document or section into one node (double-click), see what depends on a section, filter
by node label and relationship type, switch layouts and export a PNG. It only reads from Neo4j. It needs Node.js
20.19+ or 22.12+.

```
uv sync --extra embed --extra viz
cd web && npm ci && npm run build && cd ..
uv run depgraph-viz                  # http://127.0.0.1:8765, API docs at /api/docs
```

For frontend work, run `uv run depgraph-viz` and `cd web && npm run dev` (UI on http://localhost:5173, `/api`
proxied to the server).

Started from the repository root, the viewer also has an **Upload** button that uploads into `config/data.yaml`'s
dataset, as `depgraph-upload` does. Upload routes are added only when that config has `upload.enabled: true` and the
server listens on `127.0.0.1` or `localhost`.

While `g5` runs, the viewer shows that run empty or partly loaded: G5 deletes the run, then loads it again. If `g5` is interrupted, run it again.

Neo4j credentials come from `.env` (the keys G5 uses). Optional settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `DEPGRAPH_VIZ_HOST` / `DEPGRAPH_VIZ_PORT` | `127.0.0.1` / `8765` | where the server listens |
| `DEPGRAPH_VIZ_ENV_FILE` | `.env` | file with the Neo4j credentials |
| `DEPGRAPH_VIZ_DATABASE` | server default | Neo4j database (Bolt only; with an `https://` URI, add `/db/<name>` to it) |
| `DEPGRAPH_VIZ_STATIC_DIR` | `web/dist` | built frontend |
| `DEPGRAPH_VIZ_OVERVIEW_LIMIT` | `300` | node cap of `/api/graph` when a request sets no `limit`; the web page asks for `DEPGRAPH_VIZ_MAX_NODES` |
| `DEPGRAPH_VIZ_MAX_NODES` / `DEPGRAPH_VIZ_MAX_EDGES` | `2000` / `5000` | largest result any request may ask for |
| `DEPGRAPH_VIZ_PREVIEW_CHARS` | `280` | section text sent with graph nodes |
| `DEPGRAPH_VIZ_UPLOAD_CONFIG` | `config/data.yaml` if it exists | config for uploads; set it empty for a read-only viewer |

Security: credentials stay on the server, only fixed parameterised read queries run, and responses carry a strict
Content-Security-Policy. Before you expose the viewer beyond your machine, connect it with a read-only Neo4j user in
its own env file, put it behind authentication, and only then bind to another address.

## Project layout

```
src/depgraph/
  core/       run config, errors, run-folder layout, file helpers, run records
  ingest/     markdown folders -> documents, sections, links
  graph/      node and edge schemas, passages, RELATED criteria, versions, statistics
  clients/    LLM server, embedding model, Neo4j
  pipeline/   the `depgraph` command and stages G0-G5
  upload/     `depgraph-upload`: versioned uploads, review gates, purge, rollback
  viewer/     `depgraph-viz`: the graph API and upload routes
web/          the viewer's frontend (React, Cytoscape.js)
config/       run configs; data.yaml is the one for your own documents
prompts/      the LLM prompts
tests/        tests, one folder per package, plus regression/
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE](LICENSE). `tests/fixtures/` contains pages from the
[Kubernetes documentation](https://github.com/kubernetes/website), which is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by The Kubernetes Authors.

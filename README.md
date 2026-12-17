# agentic-knowledge-management

Builds a dependency graph of markdown documents and loads it into Neo4j. Design and decisions:
[`docs/pilot_plan.md`](docs/pilot_plan.md), [`docs/decisions.md`](docs/decisions.md).

## Install

```
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed
```

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/). G2 and G4 run the embedding model
(`Qwen/Qwen3-Embedding-8B`) on an NVIDIA GPU with 20 GB+ VRAM; the first run downloads about 16 GB of weights.
The other stages need no GPU.

For the K8s configs (`config/dev*.yaml`, `config/run.yaml`) also clone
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

Out of GPU memory: set `EMBEDDING_BATCH_SIZE=2` in `.env`. Bolt (port 7687) blocked by a proxy: use
`NEO4J_URI=https://<id>.databases.neo4j.io`.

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

To run on the Kubernetes pages instead, use `config/dev.yaml` (6 pages, quick) or `config/run.yaml` (full).

Exit codes: `0` ok, `2` setup problem (config, `.env`, earlier stage missing, server unreachable), `3` checks
failed, `4` too few cross-document DEPENDS after G4. Add `--debug` for a full traceback.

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

Files that look like they hold secrets or personal data are refused at commit. Details:
[`docs/upload_plan.md`](docs/upload_plan.md).

## Graph viewer

```
uv sync --extra embed --extra viz
cd web && npm ci && npm run build && cd ..
uv run depgraph-viz                  # http://127.0.0.1:8765
```

Started from the repository root, the viewer also has an Upload button that uploads into `config/data.yaml`'s
dataset. To start it read-only, set `DEPGRAPH_VIZ_UPLOAD_CONFIG=""`. Settings: [`viz/README.md`](viz/README.md).

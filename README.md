# agentic-knowledge-management — document dependency graph pilot

Pilot that builds a **document dependency graph** (Document / Section nodes; `CONTAINS`, `REFERENCES`,
`RELATED`, `DEPENDS` edges) from a folder of raw markdown. The pilot uses the Kubernetes `concepts/` pages at the
T0 snapshot in [kms-dataset](https://github.com/Munggon221133/kms-dataset) (`kubernetes/`, v0.1 layout).

- Plan: [`docs/pilot_plan.md`](docs/pilot_plan.md)
- Workflow diagram (draw.io; open in diagrams.net or the VS Code Draw.io extension): [`docs/graph_workflow.drawio`](docs/graph_workflow.drawio)
- Changes from the plan and data-driven decisions: [`docs/decisions.md`](docs/decisions.md)
- Code audit and the 2026-12 restructure: [`docs/audit_2026-12.md`](docs/audit_2026-12.md)
- Redesign (raw markdown in, dataset-agnostic engine): [`docs/redesign_plan.md`](docs/redesign_plan.md) — phases 1–4 done

| Stage | Status | Command |
| --- | --- | --- |
| G0 ingest `dataset.root` → `output/<run_id>/corpus/`, statistics, env checks | done, byte-identical to v0.2 on K8s T0 | `uv run depgraph --config config/dev.yaml g0 [--no-env]` |
| (ingest only, any folder) | done | `uv run depgraph ingest --dataset <folder> [--out <dir>]` |
| G1 structural nodes/edges | done | `uv run depgraph --config config/dev.yaml g1 [--force]` |
| G2 embedding + RELATED | done | `uv run depgraph --config config/dev.yaml g2 [--force]` |
| G3 DEPENDS within documents | done | `uv run depgraph --config config/dev.yaml g3` |
| G4 DEPENDS across documents | done on dev subset; post-G4 checkpoint not met (exit 4) | `uv run depgraph --config config/dev.yaml g4 [--candidates-only]` |
| G5 load into Neo4j Aura + checks | done (Neo4j 5.27-aura) | `uv run depgraph --config config/dev.yaml g5` |

## Setup (same on Windows and macOS)

```
git clone https://github.com/Munggon221133/kms-dataset.git      # next to this repo; main has the v0.1 layout
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed      # torch + sentence-transformers, needed from G2 on
```

The run config says where the data is:

```yaml
dataset:
  root: ../kms-dataset/kubernetes        # docs/**/*.md (+ dataset.yaml, _site/); read-only; relative to this repo
  holdout: ../kms-dataset/kubernetes/eval/rq1/link_masks.jsonl   # optional: links left out of the graph (RQ1)
scope:
  include: ["concepts/**"]          # globs relative to docs/
  limit_docs: null
```

A new dataset is a folder with `docs/` (and a `dataset.yaml` if it is not plain CommonMark; see
`../kms-dataset/kubernetes/dataset.yaml`) plus a run config pointing at it: no code change. G0 ingests it;
every later stage reads only `output/<run_id>/corpus/`. G0 and G1 stop
(exit code 2) if the folder cannot be ingested, the holdout file is missing, or the corpus was built from another
folder.

Neo4j Aura: copy `.env.example` to `.env` and fill in `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`.
`.env` is git-ignored and is the only place credentials live.

## Two machines, one code base

| | config | LLM (OpenAI-compatible server) | embedding device | scope |
| --- | --- | --- | --- | --- |
| dev (Windows, RTX 2060 6 GB) | `config/dev.yaml` | `qwen3.5:4b-q4_K_M` | `cuda` | `kms-dataset/kubernetes_test` (the 6 `concepts/workloads/pods/` pages) |
| run (M3 Pro 36 GB) | `config/run.yaml` | Qwen3.8-27B 4-bit (confirm the name with `GET <base_url>/models`) | `mps` | all of `concepts/` |

Pick the config with `--config` or the `DEPGRAPH_CONFIG` environment variable. Run one stage at a time;
do not keep e5, the LLM and anything else heavy loaded together. On the M3 Pro, disable sleep and keep it on power.

The LLM always runs behind an OpenAI-compatible server (vLLM, llama.cpp server, LM Studio; decision 59), local or
over VPN. Nothing asks that server to unload its model: if it shares the GPU with e5 (G2, and G4's term step), stop
it for those steps or set `embedding.device: cpu`.

## Point the run at an LLM server (local or over VPN)

The LLM endpoint can be on the same machine or on another one, and changing it needs no code or yaml edit:
`LLM_BASE_URL` and `LLM_MODEL` in `.env` replace `llm.base_url` (default `http://localhost:8000/v1`) and `llm.model`
from the run config
(every other `llm` value, sampling included, still comes from the yaml). G3, G4, the model check and the G0/`check-llm`
environment check all read that one `llm` setting. The names that were used are recorded in
`runs/<run_id>/config.json` as `env_overrides`.

1. Setup as above (`uv sync --extra embed`; e5 runs on the Mac's `mps`).
2. `cp .env.example .env`, then set the LLM lines (there is no `LLM_API` any more; a leftover one is ignored):
   ```
   LLM_BASE_URL=http://<host>:8000/v1
   LLM_MODEL=<name the server lists under /v1/models>
   ```
   If the server needs a key, add `LLM_API_KEY=<key>`: it is sent in the header `llm.api_key_header`
   (`x-bf-vk` in `config/*.yaml`; `LLM_API_KEY_HEADER` in `.env` overrides it, and `Authorization` sends
   `Bearer <key>`). The key is never written to `runs/` or printed; `check-llm` shows only the header name.
3. Connect the VPN yourself if the server is remote, then check the endpoint (exit 0 = reachable, model served, one tiny call answered):
   ```
   uv run depgraph --config config/run.yaml check-llm
   ```
4. Run the stages one at a time as usual: `uv run depgraph --config config/run.yaml g0`, then `g1` … `g5`.

On the LLM server:
- over VPN it must listen on the VPN interface, not only on `127.0.0.1` (vLLM `--host 0.0.0.0`);
- the context length is the server's own setting (vLLM `--max-model-len`, llama.cpp `-c`, LM Studio load
  settings): it cannot be sent per request, so set at least 8192 on the server;
- `top_k`, `seed` and Qwen's thinking switch (`chat_template_kwargs.enable_thinking`) are sent as extra fields; vLLM
  and llama.cpp server honour them; check others with a smoke run before measuring.

If the VPN is down or the host is wrong, connecting fails after `llm.connect_timeout_s` (10 s) per attempt, is
retried `llm.max_attempts` times (3, pause `retry_backoff_s` × attempt), and the stage stops with exit code 2 and a
message naming the URL and `LLM_BASE_URL`. A slow answer is a different error: it waits up to `llm.timeout_s`
(600 s). Answers already in `cache/llm.sqlite` are reused after a stop, and the cache does not depend on the URL,
so moving the server keeps it. Answers cached before decision 59 (Ollama, or a key with `num_ctx`) are not reused.

## Outputs

- `output/<run_id>/` — JSONL per stage and `stats/` (not in Git)
- `runs/<run_id>/config.json` — effective config, code commit, dataset folder (+ its git commit), per-stage records (not in Git, except
  the run machine's file, which is force-added with the reports)
- `cache/` — LLM cache (from G3), back up outside Git after each stage on the run machine

Every stage is deterministic and resumable: G1 and G2 skip work if their outputs already match their inputs
(`--force` rebuilds), and G3/G4 never repeat a cached LLM call.

Exit codes: 0 ok; 2 setup problem or missing input (invalid config, no config given, dataset folder or holdout, stale
corpus, an earlier stage has not run, missing `.env` keys, Neo4j unreachable, LLM server unreachable or model not
served); 3 stop rule in the first calls (G3/G4; checked after `depends.stop_check_calls` calls, or after the last call
when a step has fewer) or failed checks (G1 graph checks, G5 Neo4j checks); 4 post-G4 checkpoint not met. stdout is
the stage's JSON summary, printed whole. The message goes to
stderr; `--debug` shows the full traceback instead, `--verbose` adds a debug log (one line per LLM call, each file
written), e.g. `uv run depgraph --config config/dev.yaml --verbose g3`.

## Code layout

```
src/depgraph/
  cli.py          the `depgraph` command: one handler per command; the only place errors become exit codes
  config.py       YAML -> validated pydantic models; unknown keys are an error
  errors.py       DepgraphError (exit 1) and SetupError (2), StopRuleError (3/4), CheckFailed (3)
  core/           pure logic, no I/O: output schemas and ids, evidence check, term matching, RELATED rules, stats,
                  link masking; markdown/ (sections, blocks, links, edges), dialects/ (commonmark, hugo),
                  dataset_spec.py (dataset.yaml) and scope.py (which files are documents)
  infra/          the outside world: JSON(L) files, run records, dataset folders (source.py), the run's corpus (corpus.py), tokenizer,
                  OpenAI-compatible LLM client + SQLite cache (llm),
                  e5 embeddings (torch imported lazily), Neo4j (credentials, Cypher, batched loads)
  pipeline/       one module per stage (ingest, g0_corpus ... g5_neo4j) plus shared helpers (common.py,
                  depends.py) and parity.py (compare an ingest output with a reference corpus)
  model_check/    the human-labelled sheet (sheet.py) and the variant runner / report (run.py)
tests/            pytest; no LLM server, GPU, model download or Neo4j needed (fakes in conftest.py / test_stages.py)
config/ prompts/ docs/ model_check/   configs, versioned prompts, plan + decisions, the committed gold labels
```

Imports point inwards: `cli -> pipeline / model_check -> infra -> core` (`config` and `errors` are shared; `errors`
imports nothing, `core` only `core`). A stage never imports another stage; what two stages share lives in the
pipeline libraries (`common.py`, `depends.py`, `ingest.py`, `parity.py`), `core/` or `infra/`, and `model_check`
uses only `pipeline/common.py` and `pipeline/depends.py`. `tests/test_architecture.py` checks these rules.
Library code raises a `DepgraphError` subclass (never `SystemExit`); only `cli.main` prints it and picks the exit code.
Why: each stage can be read, tested and re-run on its own, and the LLM wire format, torch and Neo4j specifics stay in one
place each. There are no interfaces or factories on purpose: there is one LLM backend and one graph store, and
the tests replace them with small fakes.

## Development

```
uv sync --extra embed            # without --extra embed, uv removes torch from .venv
uv run pytest                    # 197 tests, ~6 s; add --cov=depgraph for coverage
uv run ruff check .              # lint (pycodestyle, pyflakes, isort, pyupgrade, bugbear, simplify)
uv run ruff format .             # formatting, line length 120
uv run mypy                      # type check of src/depgraph (all functions annotated)
uv build                         # wheel + sdist
```

Tool settings live in `pyproject.toml`. `git config blame.ignoreRevsFile .git-blame-ignore-revs` hides the
formatting-only commit from `git blame`. Add a dependency with `uv add` (runtime) or `uv add --dev` (tools) so
`uv.lock` stays in step; `torch` and `sentence-transformers` stay in the optional `embed` extra (CUDA wheels on
Windows/Linux, the default wheel with MPS on macOS).

## Model check (30 + 40 pairs, before G3/G4 on the run machine)

1. Sheet: `uv run depgraph --config config/dev_concepts.yaml model-check-sheet [--reviewers r1,r2]` writes
   `model_check/sheet.csv` (and one copy per reviewer). People fill `label` with yes / no / unsure. Never an LLM.
   With two reviewers, put the agreed labels in `sheet.csv`; kappa is computed from `sheet_<name>.csv`.
   `model_check/pairs.jsonl`, `sheet.csv`, `batch2_sheet.csv` and `sheet_meta.json` are in Git (decision 49), so
   the run machine gets the labels with `git pull`. Per-reviewer copies stay local; copy them over by hand for kappa.
   Batch 2 (decision 48): `uv run depgraph --config config/dev_concepts.yaml model-check-extend` adds the
   `model_check.extra` pairs (20 G3 + 20 G4, mc-31 onward) to `pairs.jsonl` and writes them alone to
   `model_check/batch2_sheet.csv`. Label it the same way; the report merges both sheets.
2. On the M3 Pro, after G1 with `config/run.yaml` (first set the four names in `model_check.variants` to what the
   server lists under `GET <base_url>/models`):
   ```
   uv run depgraph --config config/run.yaml model-check-run --variant A
   uv run depgraph --config config/run.yaml model-check-run --variant B
   uv run depgraph --config config/run.yaml model-check-run --variant C
   uv run depgraph --config config/run.yaml model-check-run --variant D
   uv run depgraph --config config/run.yaml model-check-run --variant <best> --repeat 1
   uv run depgraph --config config/run.yaml model-check-run --variant <best> --repeat 2
   uv run depgraph --config config/run.yaml model-check-report --candidates-file <candidates.jsonl>
   ```
   One variant per command; the server must serve that variant's model. `model_check/report.md` is committed.
   Until G4 runs there, pass the dev candidates (`output/dev-concepts-01/candidates.jsonl`, copied over) for the
   G4 time estimate, and say so in the report.

## LLM calls and thinking mode

LLM calls go to `<base_url>/chat/completions` on an OpenAI-compatible server (see "Point the run at an LLM
server"); all wire-format code is in `src/depgraph/infra/llm.py`. Ollama's native API was removed (decision 59).
Every call is cached in `cache/llm.sqlite`; re-running a stage never repeats a cached call. Back up `cache/`
outside Git after each stage on the run machine.

| model | thinking off | thinking on |
| --- | --- | --- |
| any Qwen (vLLM, llama.cpp server) | `chat_template_kwargs.enable_thinking: false` | `enable_thinking: true` + `reasoning_effort` when set |
| Qwen3.5-4B, Qwen3.8-27B, Qwen3.6-35B-A3B | to test on the server with `check-llm` and a smoke run | to test |

Prompts live in `prompts/<name>_v<N>.md`. Never edit one: copy it to the next version.

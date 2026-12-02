# agentic-knowledge-management — document dependency graph pilot

Pilot that builds a **document dependency graph** (Document / Section nodes; `CONTAINS`, `REFERENCES`,
`RELATED`, `DEPENDS` edges) from the Kubernetes `concepts/` pages of
[kms-dataset](https://github.com/Munggon221133/kms-dataset) v0.2.

- Plan: [`docs/pilot_plan.md`](docs/pilot_plan.md)
- Changes from the plan and data-driven decisions: [`docs/decisions.md`](docs/decisions.md)

| Stage | Status | Command |
| --- | --- | --- |
| G0 corpus check | done | `uv run depgraph --config config/dev.yaml g0` |
| G1 structural nodes/edges | done | `uv run depgraph --config config/dev.yaml g1` |
| G2 embedding + RELATED | done | `uv run depgraph --config config/dev.yaml g2` |
| G3 DEPENDS within documents | done | `uv run depgraph --config config/dev.yaml g3` |
| G4 DEPENDS across documents | done on dev subset; post-G4 checkpoint not met (exit 4) | `uv run depgraph --config config/dev.yaml g4` |
| G5 load into Neo4j Aura + checks | done (Neo4j 5.27-aura) | `uv run depgraph --config config/dev.yaml g5` |

## Setup (same on Windows and macOS)

```
git clone https://github.com/Munggon221133/kms-dataset.git      # next to this repo, checkout v0.2
git -C kms-dataset checkout v0.2
git clone https://github.com/munggonkbtg/agentic-knowledge-management.git
cd agentic-knowledge-management
uv sync --extra embed      # torch + sentence-transformers, needed from G2 on
```

`paths.dataset` in the config points at `../kms-dataset`. The dataset is read-only; if
`data/processed/k8s/units.jsonl` is missing, build it inside kms-dataset with `uv run kmsdata acquire`
then `uv run kmsdata build-all`. G0 stops (exit code 2) if checksums do not match `MANIFEST.json`.

Neo4j Aura: copy `.env.example` to `.env` and fill in `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`.
`.env` is git-ignored and is the only place credentials live.

## Two machines, one code base

| | config | LLM (Ollama) | embedding device | scope |
| --- | --- | --- | --- | --- |
| dev (Windows, RTX 2060 6 GB) | `config/dev.yaml` | `qwen3.5:4b-q4_K_M` | `cuda` | `concepts/workloads/pods/` (6 pages) |
| run (M3 Pro 36 GB) | `config/run.yaml` | Qwen3.8-27B 4-bit (confirm tag with `ollama list`) | `mps` | all of `concepts/` |

Pick the config with `--config` or the `DEPGRAPH_CONFIG` environment variable. Run one stage at a time;
do not keep e5, the LLM and anything else heavy loaded together. On the M3 Pro, disable sleep and keep it on power.

## Outputs

- `output/<run_id>/` — JSONL per stage and `stats/` (not in Git)
- `runs/<run_id>/config.json` — effective config, code commit, dataset commit, per-stage records (not in Git, except
  the run machine's file, which is force-added with the reports)
- `cache/` — LLM cache (from G3), back up outside Git after each stage on the run machine

Every stage is deterministic and resumable: G1 skips work if its outputs already match its inputs (`--force` rebuilds).

## Tests

```
uv run pytest
```

## Model check (30 + 40 pairs, before G3/G4 on the run machine)

1. Sheet: `uv run depgraph --config config/dev_concepts.yaml model-check-sheet [--reviewers r1,r2]` writes
   `model_check/sheet.csv` (and one copy per reviewer). People fill `label` with yes / no / unsure. Never an LLM.
   With two reviewers, put the agreed labels in `sheet.csv`; kappa is computed from `sheet_<name>.csv`.
   `model_check/pairs.jsonl`, `sheet.csv`, `batch2_sheet.csv` and `sheet_meta.json` are in Git (decision 49), so
   the run machine gets the labels with `git pull`. Per-reviewer copies stay local; copy them over by hand for kappa.
   Batch 2 (decision 48): `uv run depgraph --config config/dev_concepts.yaml model-check-extend` adds the
   `model_check.extra` pairs (20 G3 + 20 G4, mc-31 onward) to `pairs.jsonl` and writes them alone to
   `model_check/batch2_sheet.csv`. Label it the same way; the report merges both sheets.
2. On the M3 Pro, after G1 with `config/run.yaml` (confirm the four tags in `model_check.variants` first):
   ```
   uv run depgraph --config config/run.yaml model-check-run --variant A
   uv run depgraph --config config/run.yaml model-check-run --variant B
   uv run depgraph --config config/run.yaml model-check-run --variant C
   uv run depgraph --config config/run.yaml model-check-run --variant D
   uv run depgraph --config config/run.yaml model-check-run --variant <best> --repeat 1
   uv run depgraph --config config/run.yaml model-check-run --variant <best> --repeat 2
   uv run depgraph --config config/run.yaml model-check-report --candidates-file <candidates.jsonl>
   ```
   One variant per command, so only one model is loaded. `model_check/report.md` is committed.
   Until G4 runs there, pass the dev candidates (`output/dev-concepts-01/candidates.jsonl`, copied over) for the
   G4 time estimate, and say so in the report.

## LLM calls and thinking mode

LLM calls go to Ollama's native `/api/chat` (not `/v1`, which ignores `num_ctx` and has no `top_k`).
Every call is cached in `cache/llm.sqlite`; re-running a stage never repeats a cached call. Back up `cache/`
outside Git after each stage on the run machine.

| model | thinking off | thinking on |
| --- | --- | --- |
| `qwen3.5:4b-q4_K_M` (Ollama 0.40.19) | `"think": false` on `/api/chat` (tested) | `"think": true` or an effort level |
| Qwen3.8-27B, Qwen3.6-35B-A3B | to test on the M3 Pro | to test on the M3 Pro |

Prompts live in `prompts/<name>_v<N>.md`. Never edit one: copy it to the next version.

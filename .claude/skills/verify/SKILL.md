---
name: verify
description: How to verify changes in agentic-knowledge-management at its real surface (the `depgraph` CLI).
---

# Verify depgraph changes

Surface = the `depgraph` CLI (`uv run depgraph ...`). Stages write under `output/<run_id>/`; send ad-hoc output to a
scratch folder with `--out` where the command has it.

## Ingest (raw markdown -> corpus)

- Small datasets in the repo: `tests/fixtures/datasets/mini-hugo` (dataset.yaml, hugo) and `mini-commonmark` (no spec).
  `uv run depgraph ingest --dataset tests/fixtures/datasets/mini-hugo --out <tmp>`
- K8s T0 parity (needs `../kms-dataset/data/raw/k8s-website`): build the dataset folder as in the comments of
  `docs/datasets/k8s-t0.dataset.yaml`, then `ingest` and
  `uv run depgraph parity-check --corpus <out> --against ../kms-dataset/data/processed/k8s` (exit 0 = byte-identical;
  ~10 s). Expected counts: 419 documents, 19,433 units, 21,321 edges, 151 unresolved links (= v0.2's 23 unresolved +
  128 static_generated).
- Read-only check: hash the dataset folder before and after ingest.

## G0/G1 from the dataset folder

- Copy `config/dev.yaml` to a scratch folder with absolute `dataset.root`/`holdout`, `paths.output`/`runs` in scratch
  and `paths.cache`/`prompts` pointing at the repo; then `g0 --no-env` and `g1` with that config.
- Local K8s folder: `data/datasets/k8s-t0` (git-ignored). Expected G1: dev-pods-01 6 documents / 69 sections /
  22 REFERENCES; dev-concepts-01 109 / 1,254 / 528.
- G3 replay without calling Ollama: set `llm.base_url` to `http://127.0.0.1:9`; an uncached call then fails.

## Gotchas

- `uv add` / `uv sync` without `--extra embed` removes torch; run `uv sync --extra embed` before G2/G4.
- Windows console is cp874: when printing JSONL text from a helper script set `PYTHONIOENCODING=utf-8`.
- `--config` without `--out` writes `output/<run_id>/corpus/`; remove it afterwards if it was only a check.
- Stages G3/G4 need Ollama and G5 needs Neo4j credentials in `.env`; do not drive G5 against the shared Aura
  instance unless asked (it deletes and reloads that run_id).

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
- Real-page golden test: `tests/test_golden_k8s.py` (13 K8s pages, expected corpus in `tests/fixtures/golden/k8s/`).
- Full K8s T0: `uv run depgraph ingest --dataset ../kms-dataset/kubernetes --out <tmp>`. Expected: 419
  documents, 19,424 units, 21,323 edges (19,433 and 21,332 before decision 119), 698 unresolved links (links to pages outside the 419). To compare with
  v0.2: `git -C ../kms-dataset show legacy/kmsdata:data/processed/k8s/documents.jsonl` plus `units`/`edges` from a
  v0.2 build, drop `n_tokens` from the v0.2 records (ingest-v2 writes none, decision 86), then compare record by
  record; `tests/test_golden_k8s.py` does this for 13 pages.
- Token counts: G1 counts with the embedding tokenizer only (no weights). G0 `sections.tokens` needs the tokenizer
  (`g0` without `--no-env`); G1 `nodes.sections_truncated_for_embedding` counts what G2 truncates; G2 `truncated_sections` lists it.
- Read-only check: hash the dataset folder before and after ingest.

## G0/G1 from the dataset folder

- Copy `config/dev.yaml` to a scratch folder with absolute `dataset.root`/`holdout`, `paths.output`/`runs` in scratch
  and `paths.cache`/`prompts` pointing at the repo; then `g0 --no-env` and `g1` with that config.
- In-repo `data/` (config/data.yaml, run_id data-01): copy a fixture's `docs/` into `data/docs/`, run `g0 --no-env`
  and `g1`, then remove `data/docs/`, `output/data-01/` and `runs/data-01/` (data/ contents are git-ignored).
- K8s folders: `../kms-dataset/kubernetes` (419 pages; dev_concepts.yaml, run.yaml) and `../kms-dataset/kubernetes_test`
  (the 6 pods pages; dev.yaml). Expected G1: dev-pods-01 6 documents / 69 sections / 22 REFERENCES / 9 masks,
  0 out-of-scope links (95 unresolved at ingest); dev-concepts-01 109 / 1,254 / 526 (528 before decision 75 dropped 6 sibling links of masked URLs).
- G3 replay without calling the LLM server: set `llm.base_url` (or `LLM_BASE_URL` in the shell) to `http://127.0.0.1:9`;
  an uncached call then fails with exit 2 and the "cannot reach the LLM" message.
- LLM endpoint check: `uv run depgraph --config <yaml> check-llm` (exit 0 ok, 2 not reachable / model not served).
  A `.env` in the repo root overrides the shell for `LLM_*`; tests clear `LLM_*` from the shell (conftest).

## Gotchas

- `uv add` / `uv sync` without `--extra embed` removes torch; run `uv sync --extra embed` before G2/G4.
- Windows console is cp874: when printing JSONL text from a helper script set `PYTHONIOENCODING=utf-8`.
- `--config` without `--out` writes `output/<run_id>/corpus/`; remove it afterwards if it was only a check.
- Stages G3/G4 need an OpenAI-compatible LLM server (decision 59) and G5 needs Neo4j credentials in `.env`; do not drive G5 against the shared Aura
  instance unless asked (it deletes and reloads that run_id).

# Decisions and changes from `docs/pilot_plan.md`

Each item says who decided it. Anything not listed follows the plan as written.

## Changes from the researcher (2026-12-01)

1. **Neo4j Aura instead of Docker.** No Docker install. Credentials come only from `.env`
   (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`), never from config, code, logs or commits.
2. Load into Neo4j with the Python driver, `UNWIND` in batches of 500–1,000 (`neo4j.batch_size`). No `LOAD CSV`.
3. Every node and edge has `run_id`. Before loading a run, delete only nodes/edges of that `run_id`; never the whole database.
4. The Neo4j version reported by the server is written to `runs/<run_id>/config.json`.
5. Only `RELATED` edges at the one threshold the researcher picks (`related.load_threshold`) are loaded into Neo4j; all thresholds stay in JSONL.
6. Work stage by stage; stop after G0 + G1 on the dev subset and ask before G2.

## Data-driven decisions (found in kms-dataset v0.2)

7. **`REFERENCES` that point at a whole page** (1,472 of 2,307 dataset links) are mapped to that page's
   `<doc_id>#_intro` section; if a page has no `_intro` section (1 page in `concepts/`), to its first section by `order`.
   `attrs.target_kind` keeps the original target type (`document`, `section`, or `block`). Agreed with the researcher.
8. **Masked links are still present in `edges.jsonl`** (all 388). G1 removes them by `edge_id` before lifting.
9. Self-loops created by lifting (a section linking to its own anchor) are dropped and counted in `stats_g1.json`.
10. `truncated_for_embedding` uses the embedding model's tokenizer (multilingual-e5-large), counted with the
    `query: ` prefix and special tokens. The dataset's `n_tokens` is tiktoken `o200k_base`, so G0 reports both counts.
    The final e5 prefix is fixed in G2 after reading the model card.
11. Dev subset = `content/en/docs/concepts/workloads/pods/` (6 pages, chosen by sorted `doc_id`).
    Links from the subset to other `concepts/` pages go to `edges_out_of_scope.jsonl` in the dev run.
12. Node ids are dataset `unit_id`s; nodes also carry `parent_id` and `run_id` (extra fields, allowed by the plan).
13. REFERENCES edges also keep `dataset_edge_ids` in `attrs` so each lifted edge traces back to the dataset links.

## Observations to carry forward

- Ollama 0.40.19 with `qwen3.5:4b-q4_K_M` returns reasoning in a separate `message.reasoning` field by default
  (thinking is on unless disabled). The way to switch it off is tested before G3 and recorded in the README.
- G3 at window 5 on all of `concepts/`: 4,785 pairs → 9,570 directed LLM calls (window 10: 15,358). Needed for the 72 h stop check.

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

## G2 (embedding and RELATED)

14. e5 model card (intfloat/multilingual-e5-large, read 2026-12-01): symmetric tasks such as semantic similarity
    use the `query: ` prefix on both sides; inputs are truncated at 512 tokens; mean pooling + L2 normalisation.
    Config pins `embedding.revision` to the Hugging Face commit seen that day (`3d7cfbd...`).
15. **The plan's thresholds 0.70–0.90 did not separate pairs** (measured, all of `concepts/`, 1,254 sections,
    785,631 pairs): min cosine 0.72, median 0.85, p99 0.915. At 0.70 every section linked to all 1,253 others;
    at 0.85, 700 per section; at 0.90, 57 per section (median 24). The edge file at >= 0.70 was 365 MB. This matches
    the model card (scores cluster at 0.7–1.0; only the order matters).
16. **Researcher decision (2026-12-01): RELATED = per-section top-k neighbours plus high cosine cutoffs.**
    Config: `related.thresholds: [0.90, 0.92, 0.94, 0.96]`, `related.top_k: [5, 10]`. A pair is stored if
    cosine >= 0.90 or either endpoint has the other among its 10 nearest. Each edge keeps `cosine`, `rank_source`
    (rank of target in source's list) and `rank_target`, so rules `cosine:t`, `top_k:k` (either side) and
    `mutual_top_k:k` (both sides) are filtered at use. Ties in rank are broken by `node_id`. Only
    `related.load_criterion` (one of those rule names) goes to Neo4j (G5); it is not fixed in the pilot.
17. Review sample: `sample_per_band` pairs per disjoint band — cosine `[0.90,0.92)`, `[0.92,0.94)`, `[0.94,0.96)`,
    `[0.96,1.00]`, and neighbour rank 1–5, 6–10 — written to `output/<run_id>/review/related_sample.csv`
    (UTF-8 with BOM for Excel). A band with fewer pairs than asked gives all it has.
18. torch and sentence-transformers are an optional `embed` extra (`uv sync --extra embed`); CUDA 12.6 wheels on
    Windows/Linux, default wheels (MPS) on macOS. Embeddings are computed in float32.

## Observations to carry forward

- `concepts/extend-kubernetes/_index.md` and `concepts/extend-kubernetes/extend-cluster.md` share near-identical
  sections (25 pairs with cosine >= 0.99, several at 1.0). They are kept as they are in the dataset.

- Ollama 0.40.19 with `qwen3.5:4b-q4_K_M` returns reasoning in a separate `message.reasoning` field by default
  (thinking is on unless disabled). The way to switch it off is tested before G3 and recorded in the README.
- G3 at window 5 on all of `concepts/`: 4,785 pairs → 9,570 directed LLM calls (window 10: 15,358). Needed for the 72 h stop check.

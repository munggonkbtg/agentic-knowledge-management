# exp-impact-01 G3 (DEPENDS within a document): PARTIAL

**Unfinished run.** G3 judged 4,479 of 24,436 planned directed pairs (18%), then stopped on HTTP 429 from the LLM
gateway (10 requests per minute). G3 writes its files only at its end, so these files were rebuilt afterwards from
the cached LLM answers, with G3's own functions (`window_pairs`, `judge`, `to_edge`), in G3's order, up to the first
pair with no cached answer. No LLM request was sent to rebuild them. When the run finishes, its files replace these.

| | |
|---|---|
| Corpus | kms-dataset `kubernetes/docs`, 419 pages, 4,158 sections (3,831 with >= 20 tokens) |
| Covered | 66 pages complete, 1 partly (`network-policies.md`, 61 of 100 pairs), in G3's page order (alphabetical by path): all 67 are under `concepts/` |
| Edges | 271 (distance 1: 95, 2: 58, 3: 44, 4: 36, 5: 38) |
| Outcomes | no 4,206, edge 271, yes with a quote not found 2; no parse errors, no answers cut at max_tokens |
| Judge | `deep10/Qwen3.8-Flash-Next`, temperature 0, top_p 0.8, top_k 20, max_tokens 1024, seed 13, `reasoning_effort` null (this server still reasons under null) |
| Prompt | `depends_counterfactual@377fe6a2271a` |
| Window | 5; a section is not paired with its own ancestor or with a section under 20 tokens |
| Code | commit 72ed970, `config/exp_impact.yaml` (not committed) = `config/run.yaml` with run_id, scope `**`, holdout null, temperature 0, reasoning_effort null |

Not representative of the whole corpus: the pages covered are the first 67 in path order, and edge rates differ by
page. Do not use these files as G3 output for G5 or for the RQ1 comparison.

Files: `edges_depends_within.jsonl` (271), `depends_within_judgements.jsonl` (every call, 4,479),
`depends_within_unsure.jsonl` (empty: no "unsure" answers), `stats_g3_partial.json` (counts, config, sha256 of the
three files).

Section texts quoted in the files are from the Kubernetes documentation, CC BY 4.0, The Kubernetes Authors.

# No-LLM experiments: graph as a ranker + RRF (dev, 2026-12-24)

Question: do graphs built without any LLM call find the impacted sections of other documents better than RRF alone?
"No LLM" here means no call that asks an LLM to judge or write. The embedding model (Qwen3-Embedding-8B) is itself
built from an LLM and is still used (owner's decision). Labels are the existing ones; most events are synthetic.

Set: cross-document dev, 93 scorable events, `diff` query. Fixed: seeds 5, hops 2, decay 0.9, RRF k 60, RELATED top_k:5,
5 random graphs. Runs: `2026-12-24-nollm-R1-fusion`, `-R2-R4`, `-grid/`, `-R6-false-alarms`. Numbers below come from
`experiments/impact/nollm_analysis.py` (paired sign-flip test against RRF, 20,000 flips).

## Verdict by the criteria fixed before the runs

"Better" needed: recall@10 at least +0.03 over RRF, p < 0.05 after Holm, recall@50 not lower by more than 0.01, and
better than its own random graph. With 93 events the smallest difference we could expect to detect is about 0.075.

| comparison (pre-registered) | recall@10 difference | p (Holm) | verdict |
|---|---|---|---|
| RRF + COCHANGE ranker vs RRF | -0.144 | < 0.001 | **worse** |
| RRF + TERM ranker vs RRF | +0.030 | 0.59 | no difference |
| RRF + REFERENCES+RELATED, TERM, COCHANGE rankers vs RRF | +0.022 | 0.59 | no difference |
| the same vs RRF + RM3 feedback ranker | +0.048 | 0.40 | no difference |

No method meets "better". TERM is the one new edge kind with a signal worth following (below).

## Results

| method | recall@10 | recall@50 | MRR | vs RRF recall@10 (95% CI), p |
|---|---|---|---|---|
| BM25 | 0.611 | 0.871 | 0.591 | -0.091, 0.027 |
| embed | 0.550 | 0.786 | 0.478 | -0.152, < 0.001 |
| **RRF(BM25, embed)** | 0.702 | 0.916 | 0.637 | |
| RM3 feedback alone | 0.626 | 0.857 | 0.519 | -0.076, 0.053 |
| RRF + RM3 ranker | 0.676 | 0.916 | 0.605 | -0.026 (-0.076, +0.023), 0.32 |
| PageRank (HippoRAG 2 settings), REFERENCES+RELATED | 0.678 | 0.840 | 0.596 | -0.024, 0.36 |
| LEDGER ranking without DEPENDS | 0.683 | 0.865 | 0.611 | -0.019, 0.40 |
| score sum (`dest`), REFERENCES+RELATED | 0.707 | 0.880 | 0.625 | +0.004, 0.85 |
| score sum (`dest`), REFERENCES+RELATED+TERM | 0.723 | 0.944 | 0.623 | +0.021 (-0.005, +0.050), 0.19 |
| RRF + REFERENCES+RELATED ranker | 0.695 | 0.913 | 0.574 | -0.007, 0.70 |
| RRF + COCHANGE ranker | 0.558 | 0.878 | 0.468 | -0.144 (-0.211, -0.082), < 0.001 |
| RRF + TERM ranker | 0.732 | 0.967 | 0.582 | +0.030 (-0.024, +0.082), 0.29 |
| RRF + REFERENCES+RELATED ranker + TERM ranker | 0.750 | 0.947 | 0.586 | +0.048 (-0.004, +0.102), 0.09 |
| RRF + REFERENCES+RELATED + TERM + COCHANGE rankers | 0.724 | 0.934 | 0.539 | +0.022 (-0.029, +0.073), 0.43 |

What the numbers say:
- R1, fusion form: with the same edges, making the graph a third RRF ranker is not better than the old score sum
  (0.695 against 0.707) and costs MRR (0.574 against 0.625).
- TERM: recall@50 rises from 0.916 to 0.967 (p 0.005, a secondary metric, not corrected) and it beats its random
  graph (0.732 against 0.664, p 0.004). It costs MRR (-0.055, p 0.04). On the 12 events where RRF has nothing in the
  top 10, recall@10 is 0.19 with TERM and 0.25 with all rankers.
- COCHANGE hurts. Alone it finds little (recall@10 0.16); fused, it pushes sections of co-edited pages over the right
  ones and is worse than fusing a random graph (0.558 against 0.689). The pre-T0 history is short (from 2018-05, when
  the pages got their T0 paths): 157 edges on 124 of 419 pages.
- Other published walks on the same graph (PageRank, LEDGER ranking without DEPENDS) are below RRF, not significantly.
- RM3 feedback, which uses the top results without a graph, does not help either; TERM is not just query expansion.
- False alarms (R6): to reach mean recall 0.8, RRF has to flag 17 sections per event, RRF + TERM 14.
- Full-document query: RRF 0.622, RRF + TERM 0.678.

Choosing settings (COCHANGE min count 2 or 3, TERM df_max 5, 10 or 20) by 5-fold cross-validation grouped by fact picked
min 3 / df 5 in every fold: held-out recall@10 0.756 against 0.702 (+0.054, p 0.068). Min 3 mostly helps by removing
COCHANGE edges (41 left).

## Checks

- R0: bm25, embed, rrf, `dest` and `ledger` reproduce `2026-12-23-dev-ablation` exactly.
- Every run: `embedded` 0 (all query vectors came from the cache).
- Random graphs change 8,035 of 8,045 TERM edges and 156 of 157 COCHANGE edges.
- COCHANGE reads only ancestors of the T0 commit `40728c2f` (2020-12-31).
- A graph ranker with no edges leaves the RRF unchanged (test).

## Limits

- Deviation from the plan, decided before any run: a section's COCHANGE score is `document score x its normalised
  base score`, not "document score, ordered by base score inside the page", so a long page cannot fill the ranking.
- 93 events; labels mostly from LLM-written synthetic events that restate a value, which favours word matching.
- Only 4 scorable Git events on dev: nothing can be said about real edits.
- Settings were chosen and scored on dev. The test split was not run.
- What is lost without an LLM: DEPENDS edges with their evidence quotes, and the additive / superseding /
  conflicting classifier.

## R7: test split, one locked setting (run once, 2026-12-24)

Setting fixed on dev before the run: RRF(BM25, embed) + a REFERENCES+RELATED ranker + a TERM ranker (df_max 10, top 5),
seeds 5, hops 2, decay 0.9, k 60. Folder `2026-12-24-nollm-R7-test`. 315 events, 230 scorable, all synthetic.

| `diff` query, n = 230 | recall@10 | recall@50 | MRR |
|---|---|---|---|
| BM25 | 0.685 | 0.869 | 0.603 |
| embed | 0.625 | 0.872 | 0.566 |
| RRF | 0.752 | 0.947 | 0.662 |
| RRF + REFERENCES+RELATED + TERM rankers | 0.785 | 0.967 | 0.667 |
| difference (95% CI), paired p | +0.033 (+0.004, +0.063), 0.031 | +0.020 (+0.001, +0.038), 0.040 | +0.005, 0.80 |

- Against its 5 random graphs: 0.785 against 0.674, p < 0.001.
- Per event: better on 39, worse on 21, the same on 170.
- `full` query: recall@10 0.649 -> 0.686 (+0.037, p 0.018), recall@50 0.894 -> 0.928 (p 0.002).
- Events with human-checked labels (30): 0.810 -> 0.844.
- By type: replacing a page 0.876 -> 0.888; new page, conflicting 0.714 -> 0.756; new page, superseding 0.684 -> 0.727.

By the criteria fixed before the runs this is "better" (at least +0.03, p < 0.05, recall@50 not lower, above the
random graphs), by a narrow margin: the difference is 0.033 against a threshold of 0.03 and its interval reaches
down to +0.004. No scorable test event comes from Git, so this says nothing yet about real edits. The run embedded
1,654 new query pieces with the local model (G4 had not started).

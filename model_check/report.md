# Model check report (dev-concepts-01)

Generated 2026-12-01T15:26:25+00:00 by `depgraph model-check-report`. The code only summarises the numbers; choosing the model and thinking mode is the researcher's decision.

**Measured**: answers, scores, seconds and tokens on the labelled pairs. **Estimated**: G3 + G4 hours (measured mean seconds × call counts from this run's files).

Gold labels: sheet.csv + batch2_sheet.csv — {'no': 64, 'yes': 6}. Pairs labelled `unsure` or empty are not scored. Positive = the pipeline would create the edge (`yes` and both quotes found).

## Quality and cost (repeat 0)

| variant | model | thinking | precision | recall | accuracy | scored | parse err | evidence missing | s/pair mean (median) | def-use s mean | tokens in/out | cut by max_tokens |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dev_off | `qwen3.5:4b-q4_K_M` | off | 0.25 | 0.17 | 0.89 | 70 | 0.01 | 0.01 | 2.73 (2.34) | 1.05 | 957/91 | 0 |
| dev_on | `qwen3.5:4b-q4_K_M` | on (low) | – | 0.00 | 0.90 | 30 | 0.10 | 0.00 | 86.28 (78.32) | 137.80 | 990/3701 | 0 |

## Precision / recall per group (repeat 0)

Groups are sampled at different rates, so the overall row is not a corpus-wide rate. The pipeline judges only G3 window pairs and G4 candidates; random pairs show how often it links unrelated sections.

Gold per group: g3_window: {'no': 25, 'yes': 5}; g4_candidate: {'no': 29, 'yes': 1}; random: {'no': 10}

| variant | group | scored | tp | fp | fn | precision | recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| dev_off | g3_window | 30 | 1 | 0 | 4 | 1.00 | 0.20 |
| dev_off | g4_candidate | 30 | 0 | 3 | 1 | 0.00 | 0.00 |
| dev_off | random | 10 | 0 | 0 | 0 | – | – |
| dev_on | g3_window | 10 | 0 | 0 | 3 | – | 0.00 |
| dev_on | g4_candidate | 10 | 0 | 0 | 0 | – | – |
| dev_on | random | 10 | 0 | 0 | 0 | – | – |

## Estimated G3 + G4 time (estimate, not measured)

Counts: 9570 G3 calls, 1254 def-use calls, 4809 G4 candidates (`output\dev-concepts-01\candidates.jsonl`).

| variant | G3 h | G4 h | total h | over limit |
| --- | --- | --- | --- | --- |
| dev_off | 7.30 | 4.00 | 11.30 | False |
| dev_on | 229.40 | 163.30 | 392.60 | True |

## Stability

| variant | repeats | pairs whose outcome changed |
| --- | --- | --- |
| dev_off | [0, 1, 2] | 6 ['mc-05', 'mc-07', 'mc-15', 'mc-19', 'mc-22', 'mc-25'] |
| dev_on | [0] | 0  |

## Plan stop rules

- Every variant precision < 0.6: **True**
- Estimated G3 + G4 > 72.0 h: **dev_on**

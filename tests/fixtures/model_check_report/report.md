# Model check report (test-run)


**Measured**: answers, scores, seconds and tokens on the labelled pairs. **Estimated**: G3 + G4 hours (measured mean seconds × call counts from this run's files).

Gold labels: sheet.csv + batch2_sheet.csv — {'yes': 2, 'no': 2, 'unsure': 1}. Pairs labelled `unsure` or empty are not scored. Positive = the pipeline would create the edge (`yes` and both quotes found).

Cohen's kappa between reviewers: r1 vs r2: κ = 0.69 (n = 5, agreement 0.80)

## Quality and cost (repeat 0)

| variant | model | thinking | precision | recall | accuracy | scored | parse err | evidence missing | s/pair mean (median) | def-use s mean | tokens in/out | cut by max_tokens |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| off | `m` | off | 0.50 | 0.50 | 0.50 | 4 | 0.00 | 0.20 | 2.20 (2.20) | 1.00 | 902/42 | 0 |
| on | `m` | on (low) | 1.00 | 1.00 | 1.00 | 4 | 0.20 | 0.00 | 60.20 (60.20) | 30.00 | 902/42 | 1 |

## Precision / recall per group (repeat 0)

Groups are sampled at different rates, so the overall row is not a corpus-wide rate. The pipeline judges only G3 window pairs and G4 candidates; random pairs show how often it links unrelated sections.

Gold per group: g3_window: {'yes': 1, 'no': 1}; g4_candidate: {'yes': 1, 'no': 1}; random: {'unsure': 1}

| variant | group | scored | tp | fp | fn | precision | recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| off | g3_window | 2 | 1 | 0 | 0 | 1.00 | 1.00 |
| off | g4_candidate | 2 | 0 | 1 | 1 | 0.00 | 0.00 |
| off | random | 0 | 0 | 0 | 0 | – | – |
| on | g3_window | 2 | 1 | 0 | 0 | 1.00 | 1.00 |
| on | g4_candidate | 2 | 1 | 0 | 0 | 1.00 | 1.00 |
| on | random | 0 | 0 | 0 | 0 | – | – |

## Estimated G3 + G4 time (estimate, not measured)

Counts: 8 G3 calls, 5 def-use calls, 7 G4 candidates (`<candidates.jsonl>`).

| variant | G3 h | G4 h | total h | over limit |
| --- | --- | --- | --- | --- |
| off | 0.00 | 0.00 | 0.00 | True |
| on | 0.10 | 0.20 | 0.30 | True |

## Stability

| variant | repeats | pairs whose outcome changed |
| --- | --- | --- |
| off | [0, 1] | 1 ['mc-02'] |
| on | [0] | 0  |

## Plan stop rules

- Every variant precision < 0.6: **False**
- Estimated G3 + G4 > 0.001 h: **off, on**

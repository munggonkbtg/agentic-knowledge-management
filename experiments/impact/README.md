# impact: finding the sections an incoming document affects

Code for [`docs/impact_eval_plan.md`](../../docs/impact_eval_plan.md) (decision 84). The question: given a new
document and the knowledge base before the upload, which sections of OTHER documents must be flagged, and does
walking the graph find them better than methods that use no graph? Not installed; nothing in `src/` imports it
(`tests/test_architecture.py`).

| File | What |
|---|---|
| `audit_events.py` | Checks the event data before any method runs; `Event`, `load_events`, `section_of` |
| `harness.py` | One interface for every method (`Method`), the two queries (`full`, `diff`), ranking, scores, summary, `memo` |
| `bm25.py` | BM25 over sections, no extra dependency |
| `embedding.py` | Embedding top-k (method `embed`): G2's section vectors, the query cut into heading / token-budget pieces, best piece wins |
| `fusion.py` | Reciprocal rank fusion (`rrf`, k = 60): BM25 + embed, the strongest baseline without a graph |
| `graph.py` | Graph expansion from a base method's top n seeds over REFERENCES / RELATED / DEPENDS; `dest`: also from the destination page's sections, `max` or `sum` |
| `graph.py` (LEDGER) | `ledger`: priority by edge kind, target 100 > REFERENCES 50 > DEPENDS 30 > RELATED 10, one hop from the destination page's sections and the base method's n best (LEDGER, Findings ACL 2026, Alg. 2) |
| `false_alarms.py` | Cut-offs chosen on dev and the false alarms they give (D4, [`docs/false_alarm_metric.md`](../../docs/false_alarm_metric.md)) |
| `report.py` | `report.md` from a results folder: 95 % bootstrap intervals, and each method paired with the strongest baseline without a graph (sign-flip test) |
| `../run_impact.py` | Command line (`run`, `report`) |
| `pilot.py` | Pilot: one event's document uploaded into a scratch copy of the base run (G0-G2), and the sections of other pages reached from its added and changed sections |
| `pilot_score.py` | Pilot scores per event and their means with bootstrap intervals, by split, expected classification and label quality |
| `classify.py` | Pilot classifier: one LLM call per upload (additive / superseding / conflicting), `prompts/impact_classify.md` |
| `../run_pilot.py` | Command line of the pilot (`run`, `baselines`, `score`, `affected`) |

## Data and rules

- Events: `../kms-dataset/kubernetes/eval/incoming_documents/` (read only). Labels are `must_flag_units` lifted to
  sections; sections of the destination page are never candidates. Events without labels (additive) are counted,
  not scored.
- The whole knowledge base (419 pages, 4,158 sections), not only `concepts/`.
- **Only the `dev` split** is used to choose methods and settings. `test` was run once (2026-12-11) with settings
  fixed beforehand (`--only`, plan section 10); a new test run needs settings chosen on dev and fixed first.

## Running it

The base run is `config/exp_impact.yaml` (`exp-impact-01`: scope `**`, no holdout, passages off; see the comments
there). G2 needs the `embed` extra. `uv sync --extra embed` alone removes the `viz` extra, so sync both:

```powershell
uv sync --extra embed --extra viz
uv run depgraph --config config/exp_impact.yaml g0 --no-env
uv run depgraph --config config/exp_impact.yaml g1
uv run depgraph --config config/exp_impact.yaml g2
uv run python experiments/run_impact.py --config config/exp_impact.yaml --split dev --out experiments/impact/results/<date>
uv run python experiments/run_impact.py report --results experiments/impact/results/<date>
```

`--corpus <folder>` instead of `--config` runs BM25 alone on any corpus (`depgraph ingest` output). Graph settings
take comma lists, and every combination is run (a grid for tuning on dev):
`--graph-base bm25,embed,rrf --edge-sets REFERENCES,RELATED --seeds 5,10,20 --hops 1,2 --decay 0.3,0.5,0.7`.
`--methods dest` adds the destination page's sections as seeds (`--dest-weight`, `--combine max,sum`, `--seeds 0` for
destination seeds only). DEPENDS edge sets are skipped until G3 / G4 (LLM) have written their files.
`--depends-file <G3 output> --depends-model <LLM>` reads DEPENDS from one file instead: G3's edges, or its judgements
(maybe of an unfinished G3, so dev only). Copy a file G3 is still writing first.

False alarms (decision 114): `--target-recall 0.8` (dev only) chooses a cut-off per method and query, writes
`cutoffs.json` and adds `false_alarms` to `summary.json`; `--cutoffs <dev results>/cutoffs.json` applies frozen
cut-offs and never chooses. The `gate` rule needs the `embed` method in the same run.

`summary.json` records the commit, config (copied as `config.yaml`), seed, models and command.

`rows.jsonl` is git-ignored (`*.jsonl`); `summary.json` and `report.md` of a results folder are kept.

## Pilot

A pilot is a folder with `pilot_pages*.txt` and `pilot_events.jsonl`. The base state is the whole base run
(`config/exp_impact.yaml`, 419 pages); results are sections of the pilot pages, never of the page uploaded to.
Scores are at section level (labels lifted from blocks). The base run and the dataset are only read.

```sh
PILOT=../agentic-knowledge-management/output/exp-impact-01-g4pilot30
python experiments/run_pilot.py run --config config/exp_impact.yaml --pilot $PILOT --split dev \
    --depends-file <G4 edges> --depends-model <LLM> --out experiments/impact/results/<name>
python experiments/run_pilot.py baselines --config config/exp_impact.yaml --pilot $PILOT --split dev --out <folder>
```

`run` is one command for the whole evaluation and can be continued after a stop (same settings, same `--out`).
`--no-classifier` makes no LLM call; `--edge-types`, `--depth`, `--decay` set the walk; DEPENDS comes only from
`--depends-file`. The classifier needs the LLM address (`.env`), temperature 0 in the config, and is paced to 10
requests per 5 minutes. Each event takes about a minute (G0-G2 on the copy; G2 loads the local embedding model
for the new sections only). `--split test` only with settings fixed on dev.

Tests: `tests/test_pilot_*.py` (fake LLM server on localhost), `tests/test_impact_audit.py`, `tests/test_impact_harness.py`, `tests/test_impact_methods.py` (fake vectors,
no model, no Neo4j).

## Within-document task (pilot, 2026-12-24)

One section of a page changes; which other sections of the same page are affected? This is LEDGER's setting.
Cases: `kms-dataset/kubernetes/eval/within_doc/` (see its README: AI labels of one judge, not gold).

    uv run python experiments/impact/within_doc.py build --config config/exp_impact.yaml        # cases.jsonl
    uv run python experiments/impact/within_doc.py review-pack --config config/exp_impact.yaml  # diffs to review
    uv run python experiments/run_impact.py --config config/exp_impact.yaml --split dev \
        --within-cases ../kms-dataset/kubernetes/eval/within_doc/cases.jsonl \
        --methods bm25,embed,rrf,dest,ledger,ppr,nearest,random --graph-base rrf --seeds 0,5 --hops 2 --decay 0.9 \
        --combine sum --ledger-direction impact,both --out experiments/impact/results/<date>

With `--within-cases` the candidates are the page's sections but the changed one, and `dest`, `ledger` and `ppr` start
from the changed section (`graph.page_rest`). recall@1 and @3 are reported too: a page has a median of 15 sections.

Methods added for this (named in `--methods`, not in the default):
- `ppr`: personalised PageRank with HippoRAG 2's settings (damping 0.5, every candidate restarts at score x 0.05) on our
  edges. It is not HippoRAG 2 itself, which builds its own phrase graph. Works on the cross-document task too.
- `nearest`: distance from the changed section in page order (within-document only). `random`: chance.
- `--ledger-direction both`: LEDGER also takes the units a target points at (`~both` in the method name).

Settings are the ones fixed on the cross-document dev split; nothing is tuned on these cases.

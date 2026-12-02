# Redesign: kms-dataset (data only) + agentic-knowledge-management (processing engine)

## Context

At the moment agentic-knowledge-management (agentic-km) cannot read markdown. G0/G1 read JSONL that kmsdata in
kms-dataset has already processed (`data/processed/k8s/{documents,units,edges,link_masks}.jsonl` plus `MANIFEST.json`).
All of the parsing, normalization and link-resolution logic sits in kms-dataset, which also holds the Kubernetes /
Hugo-specific rules. Adding a new dataset therefore means writing code in kms-dataset first.

Goal: **adding a new dataset is a data operation, not a code change.**
- kms-dataset = raw markdown + metadata + evaluation data (all files, no code)
- agentic-km = every processing step, from reading raw markdown to the Neo4j graph, dataset-agnostic

Decisions confirmed by the user:
1. Evaluation assets (gold labels, annotation, llm_outputs, masks, events, splits) stay in kms-dataset **as data
   files**. kmsdata code is frozen at tag `v0.2` plus branch `legacy/kmsdata`.
2. K8s is stored as **the T0 snapshot only**. `materialize`/replay is dropped; a checkpoint needed later is added as
   its own folder.
3. The new ingest must give **unit/edge ids identical to v0.2**, so the old gold labels and the
   `model_check/pairs.jsonl` / `sheet.csv` files keep working without a mapping.

Already done: decision 51 / commit `19cbbd9` (masked links removed from node text in G1).

---

## 1. Current architecture (evidence)

**kms-dataset** (`src/kmsdata/`, 6,698 lines, Typer CLI `kmsdata`, 13 test files)
- Ingestion (~1,000 lines, to move): `corpus.py` (git ls-tree/cat-file at a SHA, `scope_reason`), `mdtext.py`
  (front matter, headings, `markdown_links`, `classify_href`, `doc_url`, `resolve_href`), `parse.py`
  (`parse_document`, `render_shortcodes`, `normalize`, `slug`, `heading_anchor`, `_unit`, `load_i18n`), `links.py`
  (`build_url_index`, `load_redirects`, `Resolver`), `graph.py` (`edge_id`, `extract_links`, `build_edges`,
  `_anchor_of`), `parse_report.py`
- Benchmark/eval (~5,700 lines, to freeze): events, synth, annotation, fact_confirm, facts, mislabel, splits,
  external, evalstats, experiment_set, review_html, consistency, graph_run, explore, `graph.build_masks` /
  `apply_masks`
- Data: `data/raw/k8s-website` (588 MB clone, not in Git), `data/processed` (146 MB; `units`/`edges` not in Git),
  `experiment_set/existing_knowledge_base` (the 419 in-scope pages at T0, raw Hugo markdown),
  `annotation/` (30 MB), `data/llm_outputs/` (30 MB), `experiment_set_replay/`
- Config: `config/default.yaml` holds the K8s scope rules (`scope_exclude_dirs`, `scope_exclude_files`,
  `scope_exclude_front_matter_true`, `docs_root`), `t0_sha`, and `tokenizer.encoding: o200k_base`

**agentic-km** pipeline: `g0` (manifest check, stats, env) → `g1` (nodes/CONTAINS/REFERENCES, masks) → `g2`
(e5 + RELATED) → `g3`/`g4` (LLM DEPENDS) → `g5` (Neo4j). Layers: `cli → pipeline → infra → core`.

## 2. Gaps and coupling

| # | Coupling | Where |
| --- | --- | --- |
| C1 | Input is processed JSONL, not markdown | `infra/dataset.py:13` `K8S_FILES`, `load_corpus` |
| C2 | Path hard-coded to `data/processed/k8s` | `config.py:104-109` `dataset_processed`, `k8s_dir` |
| C3 | Checksums checked against kms-dataset's `MANIFEST.json` | `infra/dataset.py:44` `manifest_check`, `g0_corpus.py:22`, `g1_structural.py:253` |
| C4 | Scope uses a Hugo path prefix | `scope.doc_prefix: content/en/docs/...` in `config/*.yaml` |
| C5 | Prompt names Kubernetes | `prompts/def_use_extract_v1.md:8,15,17,33` |
| C6 | RQ1 masks read from the dataset folder | `g1_structural.py` via `corpus.masks` |
| C7 | Unit/edge id algorithm lives in another repo | `parse.py:200-215`, `graph.edge_id`; gold labels and `model_check/` depend on it |
| C8 | Run records git info of `paths.dataset` | `infra/runinfo.py:45` |
| C9 | Hugo/K8s rules hidden in the data (shortcodes, i18n, url/slug/aliases, glossary) | `parse.py` `WRAPPERS`/`LINK_LIKE`, `links.py` `GLOSSARY_DIR`, `API_REF_PREFIX`, `mdtext.classify_href` (`kubernetes.io`) |
| C10 | kms-dataset rules need the git repo (ls-tree/cat-file at a SHA) | `corpus.py` |

Parity facts found in the data:
- At T0, `content/en/docs/` has 736 files (675 md, 4.6 MB). Storing all of them raw lets the url index and the scope
  rules run exactly as in v0.2.
- The redirects file at T0 is `static/_redirects`, but v0.2 reads `static/_redirects.base`, so **v0.2 used no
  redirects**. The new ingest must reproduce this (do not ship redirects for k8s-t0).
- `i18n/en.toml` at T0 is needed for normalizing headings/notes; it must be shipped with the dataset.
- 334 of 419 files have Hugo shortcodes, so a `hugo` dialect is required.
- markdown-it-py 4.3.0 and pyyaml 6.0.4 are the same version in both repos. tiktoken 0.14.0 must be added to agentic-km
  (`n_tokens` = `o200k_base`).

## 3. Responsibility boundaries

| kms-dataset (data, no code) | agentic-km (engine) |
| --- | --- |
| Raw markdown exactly as at the source, never modified | Reading folders, scope, dialect rendering, sectioning, link resolution |
| `dataset.yaml`: metadata and parsing hints as data (dialect, id prefix, scope rules, domain) | Schema validation of `dataset.yaml`, with defaults when it is absent |
| Raw site files the dialect needs (`_site/i18n/en.toml`) | Ingest → corpus → graph → Neo4j, artifacts, fingerprints |
| Eval data: holdout masks, events, gold labels, splits, annotation, llm_outputs, external sets | Reading holdout (optional) and leaving it out of the graph |
| Licences, DATASET_CARD | Scoring/evaluation adapters (later, outside the core pipeline) |

## 4. Target directory structure

**kms-dataset (v0.3)**
```
kms-dataset/
  README.md  DATASET_CARD.md  DATA_LICENSES.md  .gitattributes (eol=lf, kept)
  datasets/
    k8s-t0/
      dataset.yaml          # name, version, license, source{repo, sha, date}, dialect: hugo,
                            # id_prefix: content/en/docs/, include/exclude, exclude_front_matter_true,
                            # domain: Kubernetes, tokenizer: o200k_base, site_dir: _site
      docs/                 # = content/en/docs/ at t0_sha, all 736 files, byte-identical (LF)
      _site/i18n/en.toml    # raw source file at t0_sha
    <new-dataset>/          # adding a dataset: put folder + docs/ here (+ dataset.yaml if needed)
  eval/
    k8s-t0/
      rq1/link_masks.jsonl, link_masks_no_anchor.jsonl
      rq2/events*.jsonl  rq3/synthetic_events.jsonl  rq6/mislabel_variants/  splits.json
      incoming_documents/   # from experiment_set/incoming_documents (paths updated)
      annotation/  llm_outputs/  prompts/ (record)  reports/
    external/ wikicontradict/ text2kgbench/
```
Removed from main (kept at tag `v0.2` / branch `legacy/kmsdata`): `src/`, `tests/`, `pyproject.toml`, `uv.lock`,
`config/`, `data/raw`, `data/interim`, `data/processed/k8s/{documents,units,edges}*`,
`experiment_set/existing_knowledge_base` (duplicates `docs/`), `experiment_set_replay/` and `replay/` (they need
non-T0 snapshots).

**agentic-km**
```
src/depgraph/
  cli.py                     # + `ingest`, `parity-check`; g0 keeps the env/stats checks
  config.py                  # + DatasetRef (root, holdout, overrides); scope.include replaces doc_prefix
  core/
    markdown/                # port: parse.py, mdtext.py, slug/anchor, _unit, edge_id, extract_links
      parse.py  links.py  frontmatter.py
    dialects/                # a dict name -> functions; no interface/factory (matches the README)
      commonmark.py          # default: front matter, plain relative .md links
      hugo.py                # shortcodes, i18n, doc_url, url index (url/slug/aliases), glossary, ref/relref
    scope.py                 # include/exclude glob + front-matter flags + README (from corpus.scope_reason)
    masking.py  schemas.py (+ CorpusUnit/CorpusEdge/DatasetSpec)  related.py  terms.py ...  (kept)
  infra/
    source.py                # read dataset.yaml, list files, read UTF-8 + CRLF→LF, sha256 of every input
    dataset.py               # removed (manifest_check, K8S_FILES)
    tokens.py                # + tiktoken count (o200k_base) for n_tokens
  pipeline/
    ingest.py                # new stage: dataset folder -> output/<run_id>/corpus/
    g1_structural.py         # reads corpus/ + holdout (instead of kms-dataset)
    g0_corpus.py g2..g5      # g2-g5 unchanged
config/runs/*.yaml           # run config: dataset root + scope + pipeline params
prompts/def_use_extract_v1.md (kept for k8s)  def_use_extract_v2.md ({domain}, for new datasets)
tests/fixtures/datasets/mini-commonmark/, mini-hugo/   # small datasets for e2e
```

## 5. End-to-end pipeline (target)

```
kms-dataset/datasets/<name>/ (read-only)
   └─ ingest ─► output/<run_id>/corpus/{documents,units,edges}.jsonl + corpus/manifest.json
                   │   (dialect from dataset.yaml; scope; ids = id_prefix + relative path)
eval/<name>/rq1/link_masks.jsonl (optional holdout) ─┐
   └─ g1 ─► nodes.jsonl, edges_structural.jsonl (masks removed from edges + text)
   └─ g2 ─► embeddings, edges_related.jsonl
   └─ g3/g4 ─► edges_depends_*.jsonl   (prompt chosen per run; k8s = v1 → cache reused)
   └─ g5 ─► Neo4j (unchanged)
```
"Document enhancement" today = dialect rendering/normalization inside ingest. There is no LLM enhancement in the code
today. The extension point is a stage between ingest and g1 that writes `corpus_enhanced/` with the same schema;
it is not built in this round.

## 6. Input/Output contracts

1. **Dataset folder** (kms-dataset → ingest): `<root>/docs/**` is required. `<root>/dataset.yaml` is optional
   (when absent: dialect `commonmark`, `id_prefix: ""`, include `**/*.md`). `<root>/_site/` is optional.
   Ingest opens files read-only and never writes into `<root>`.
2. **`dataset.yaml`** → pydantic `DatasetSpec` (unknown keys are errors, like `config.py`); run config can override
   some fields.
3. **Corpus** (ingest → g1): `documents.jsonl`, `units.jsonl` (document/section/paragraph/list/code_block/table, the
   same fields as v0.2: `unit_id, doc_id, unit_type, heading_path, order, text, raw_text, content_hash, n_tokens,
   parent_id, heading_level, anchor`), `edges.jsonl` (`edge_id, source, target, edge_type, cross_document,
   evidence{anchor_text, raw_link, link_form, link_kind, resolution, n_occurrences, anchor?, anchor_resolved?}`),
   `manifest.json` (sha256 of every input file, of `dataset.yaml`, ingest version, dialect). The schemas live in
   `core/schemas.py` and are checked on write.
4. **Holdout** (eval → g1, optional): JSONL with `edge_id, source_unit_id, raw_link, rendered_href?,
   ancestor_unit_ids?`. This is the existing `link_masks.jsonl` format, used as-is.
5. **g1 → g5**: unchanged (`nodes.jsonl`, `edges_*.jsonl`, `Node`/`Edge` schemas).

## 7. Config and artifacts

- **Two kinds of config**: `dataset.yaml` (describes the data, in kms-dataset) and a run config (in agentic-km:
  `run_id`, `dataset.root`, `dataset.holdout`, `scope.include` relative to `docs/`, `limit_docs`, llm, embedding,
  related, depends, neo4j, `prompts.def_use`).
  Example: `dataset: {root: ../kms-dataset/datasets/k8s-t0, holdout: ../kms-dataset/eval/k8s-t0/rq1/link_masks.jsonl}`,
  `scope: {include: ["concepts/workloads/pods/**"], limit_docs: 10}`.
- **Artifacts**: `output/<run_id>/corpus/` (new), `output/<run_id>/*.jsonl` (as before), `stats/`, `runs/<run_id>/config.json`
  (+ dataset fingerprint from `corpus/manifest.json`, plus git info of the dataset repo if it has one),
  `cache/` (as before).
- **Immutability**: raw data is only ever read. Every fingerprint (ingest/g1/g2) hashes the inputs, so changed data
  means a new build.
- **Reproducibility**: the ingest version + dialect version are part of the fingerprint; pin markdown-it-py/pyyaml/tiktoken in `uv.lock`.

## 8. Components: reuse / refactor / move / remove

| Component | Action |
| --- | --- |
| agentic-km `core/{schemas,related,terms,evidence,stats,hashing,masking}`, `infra/{llm,embedding,neo4j_store,jsonl,tokens,envcheck}`, `pipeline/{g2..g5,common,depends}`, `model_check/` | **Reuse unchanged** |
| `g1_structural.py` (`build_structural`, `validate_graph` stay), `g0_corpus.py`, `config.py`, `runinfo.py` | **Refactor**: read corpus/holdout from new sources, `scope.include`, dataset info |
| `infra/dataset.py` (`manifest_check`, `K8S_FILES`), `config.k8s_dir`/`dataset_processed`, `scope.doc_prefix` | **Remove** |
| kmsdata `mdtext.py`, `parse.py`, `links.py` (minus git), `graph.edge_id/extract_links/build_edges/_anchor_of/reference_defs`, `corpus.scope_reason`, `parse_report.py` | **Move** into `core/markdown`, `core/dialects/hugo.py`, `core/scope.py`; swap git reads for `infra/source.py` |
| kmsdata tests `test_mdtext.py`, `test_parse_graph.py` | **Move** along with them as agentic-km unit tests |
| kmsdata events/synth/annotation/... (~5,700 lines), `materialize`, `build-all` | **Freeze** at `v0.2` / `legacy/kmsdata` |
| `prompts/def_use_extract_v1.md` | **Keep** for k8s (same cache key); add `v2` with `{domain}` for new datasets |

## 9. Migration strategy and roadmap

Strategy: **strangler.** Build the new path next to the old one, prove parity, switch, then remove the old path.
Each phase is its own PR and leaves the system runnable.

| Phase | Repo | Work | Gate |
| --- | --- | --- | --- |
| **0** | agentic-km | Masking fix | Done (`19cbbd9`) |
| **1** | agentic-km | Port the parser to `core/markdown` + `dialects/{commonmark,hugo}` + `core/scope.py` + `infra/source.py` + `pipeline/ingest.py` + `parity-check` (compares against v0.2 `data/processed/k8s`); add tiktoken | `parity-check` against the K8s T0 tree (read from `data/raw` at `t0_sha` into a temp folder): documents/units/edges **identical in every field and id**, plus the ported tests pass. **Done** (`2e5e9e6`, decision 52) |
| **2** | agentic-km | G1/G0 read `corpus/` + holdout; config `dataset:`/`scope.include`; remove `infra/dataset.py`; run configs in the new format (old configs translated) | `dev-pods-01` and `dev-concepts-01`: the new `nodes.jsonl`/`edges_structural.jsonl` are byte-identical to the `g1-v2` run before the switch; g3 replay makes 0 new LLM calls. **Done** (decision 53): byte-identical; g3 requests identical to the old code (the cache misses predate phase 2, decision 51) |
| **3** | kms-dataset | Branch `v0.3`: build `datasets/k8s-t0/` (export `content/en/docs` + `i18n/en.toml` at `t0_sha` with a one-off command from `legacy/kmsdata`), move eval data to `eval/`, update paths in `incoming_documents` README/expected.json, remove code, update README/DATASET_CARD/DATA_LICENSES, tag `v0.3` | `parity-check` with `datasets/k8s-t0` as input = identical to v0.2; sha256 of `docs/` matches the git blobs at `t0_sha`; `git grep -l "\.py$"` is empty |
| **4** | agentic-km | Point configs at kms-dataset v0.3; remove the `parity-check` dependency on v0.2 processed (keep small golden fixtures from real K8s pages); update README/pilot_plan/decisions (decision 52+) | Full run of `dev-pods-01` g0→g5 passes; G5 checks pass. Phase 3 **done** (kms-dataset `5a6e39b`, 419 pages stored instead of 736, decision 54); phase 4 **done**: g0→g5 from v0.3, G5 checks pass (G4 exit 4 = known checkpoint). Layout then changed to one folder per dataset, `kubernetes/`, labelled v0.1 with no new tag (decision 55) |
| **5** | both | Prove "data only": add a non-Hugo dataset (e.g. a small CC-BY markdown docs set chosen by the user) to `datasets/` + a run config; prompt v2 | Builds a graph g1→g5 **with no code change**; e2e test on the `mini-commonmark` fixture passes in CI |

Order: 1 → 2 → 3 → 4 → 5. Phases 1–2 do not touch kms-dataset at all, so research can carry on in the meantime.

## 10. Testing strategy and acceptance criteria

- **Unit**: tests ported from kmsdata (`test_mdtext`, `test_parse_graph`) + per-dialect tests (shortcodes, i18n,
  ref/relref, glossary, html links, custom heading ids, duplicate anchors, CRLF).
- **Golden parity** (most important): T0 K8s → compared against v0.2 in every field; keep a subset (~10 pages
  with hard shortcodes) as a committed fixture so CI does not need the 146 MB.
- **Contract**: pydantic validation of the corpus files and `dataset.yaml`; a misspelled key is an error.
- **Immutability**: hash the whole dataset folder before and after ingest; the test copies the dataset into a read-only tmp folder.
- **E2E**: `mini-commonmark` and `mini-hugo` fixtures run ingest→g1→g2 (fake embedder)→g3/g4 (fake LLM)→g5 (fake store), the same pattern as `tests/test_stages.py`.
- **Regression**: the existing 128 tests + G1 byte-identity check (phase 2) + 0 new LLM calls on g3 replay.
- **Acceptance (whole project)**: (a) adding a dataset = add a folder + run config, 0 lines of Python; (b) kms-dataset has no code;
  (c) the K8s graph matches pre-redesign results (same ids, same text, same edges); (d) raw files are untouched; (e) ruff/mypy/pytest pass.

## 11. Risks, dependencies, trade-offs

| Risk | Impact | Mitigation |
| --- | --- | --- |
| ID/text parity breaks during the port (~1,000 lines with many edge cases) | Gold labels, `model_check` and LLM cache are all invalidated | Phase 1 gate in every field; port near-verbatim first, clean up later |
| v0.2 quirks must be kept (no redirects at T0, i18n always from T0, url index built from every md file including out-of-scope ones) | Edges differ | Recorded in `dataset.yaml` (`redirects: null`) and dialect tests; store all 736 files, not just 419 |
| RQ2 git events (384 of 394) and RQ4 replay need non-T0 snapshots | They cannot run on main after phase 3 | Accepted (user decision); add each checkpoint later as its own `datasets/k8s-<sha>/` folder |
| Paths in `incoming_documents` expected.json/README refer to `existing_knowledge_base/` | The scorer reads them wrong | Rewrite paths mechanically once and review the diff; contents of the labels do not change |
| kms-dataset loses the ability to rebuild eval data (build-all) | New gold data can no longer be made on main | Use branch `legacy/kmsdata`; if new eval data is needed later, decide then whether to make a separate benchmark repo |
| Hugo dialect stays complex because of parity | Maintenance cost | It is isolated in `dialects/hugo.py`; a new dataset does not touch it |
| New dependency tiktoken | Install size | Small; needed for `n_tokens` parity |

Trade-offs: (1) parity over cleanliness: the hugo dialect reproduces v0.2 exactly, including its quirks, in exchange
for not touching the labels. (2) Frozen code over a third repo: fewer repos, but the eval data can no longer be
regenerated on main. (3) T0-only: smaller and simpler, but RQ2-git/RQ4 lose runnability.

## Verification (after implementation)

1. `uv run depgraph parity-check --dataset ../kms-dataset/datasets/k8s-t0 --against <v0.2 processed>` → 0 diff
2. `uv run pytest`, `uv run ruff check .`, `uv run mypy`
3. `uv run depgraph --config config/runs/dev-pods-01.yaml ingest` then `g1` → `diff` nodes/edges against the pre-switch run
4. `g2`, `g3` (cache hit 100%), `g4`, `g5` → G5 checks pass
5. Add `tests/fixtures/datasets/mini-commonmark` + run config → g1→g5 (fakes) pass with no code change

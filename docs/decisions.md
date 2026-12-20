# Decisions and changes from `docs/pilot_plan.md`

Each item says who decided it. Anything not listed follows the plan as written.

## Changes from the researcher (2026-12-01)

1. **Neo4j Aura instead of Docker.** No Docker install. Credentials come only from `.env`
   (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`), never from config, code, logs or commits.
2. Load into Neo4j with the Python driver, `UNWIND` in batches of 500–1,000 (`neo4j.batch_size`). No `LOAD CSV`.
3. Every node and edge has `run_id`. Before loading a run, delete only nodes/edges of that `run_id`; never the whole database.
4. The Neo4j version reported by the server is written to `runs/<run_id>/config.json`.
5. Only `RELATED` edges at the one threshold the researcher picks (`related.load_threshold`) are loaded into Neo4j; all thresholds stay in JSONL.
   *(Renamed by #16/#33: the setting is `related.load_criterion`, a rule name such as `top_k:5`.)*
6. Work stage by stage; stop after G0 + G1 on the dev subset and ask before G2.

## Data-driven decisions (found in kms-dataset v0.2)

7. **`REFERENCES` that point at a whole page** (1,472 of 2,307 dataset links) are mapped to that page's
   `<doc_id>#_intro` section; if a page has no `_intro` section (1 page in `concepts/`), to its first section by `order`.
   `attrs.target_kind` keeps the original target type (`document`, `section`, or `block`). Agreed with the researcher.
8. **Masked links are still present in `edges.jsonl`** (all 388). G1 removes them by `edge_id` before lifting, and (from `g1-v2`, decision 51) removes the link from node text too.
9. Self-loops created by lifting (a section linking to its own anchor) are dropped and counted in `stats_g1.json`
   *(the file is `output/<run_id>/stats/g1_structural.json`; per-stage stats live under `output/<run_id>/stats/`,
   and G3-G5 also copy theirs to `runs/<run_id>/stats_g<N>.json`)*.
10. `truncated_for_embedding` uses the embedding model's tokenizer (multilingual-e5-large), counted with the
    `query: ` prefix and special tokens. The dataset's `n_tokens` is tiktoken `o200k_base`, so G0 reports both counts.
    *(Superseded by #86: one tokenizer, the embedding model's, for every count.)*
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

## G3 (DEPENDS within documents)

19. **Native Ollama API instead of the OpenAI-compatible one** (researcher decision 2026-12-01). Tested on Ollama
    0.40.19: `/v1/chat/completions` ignores per-request `num_ctx` (the model stayed at 4,096) and has no `top_k`.
    The longest within-document pair on `concepts/` is 4,431 tokens before instructions, so 4,096 would truncate it
    without an error. `/api/chat` takes `think`, `num_ctx`, `top_k`, `temperature`, `top_p` and `seed` per request.
    `llm.api` stays in config so a hosted provider can be added if the 72 h stop rule fires.
20. Thinking switch (Ollama 0.40.19, `qwen3.5:4b-q4_K_M`): `/api/chat` with `"think": false` turns it off. On `/v1`
    only `reasoning_effort: "none"` worked; `think:false` and `/no_think` in the prompt did not. With thinking on,
    `llm.reasoning_effort` (e.g. `low`) is passed as `think`. To be re-tested with Qwen3.8-27B and Qwen3.6-35B-A3B
    on the M3 Pro.
21. Evidence check (`src/depgraph/evidence.py`): a quote counts only if, after the same light normalisation of quote
    and section text (NFKC, curly quotes, markdown `*` and backticks removed, whitespace collapsed, surrounding
    quote marks/ellipses/trailing punctuation trimmed), it is an exact, case-sensitive substring of at least 8
    characters. A `yes` with either quote missing is not an edge (`yes_evidence_missing`).
22. Window distance = positions apart in the document's sections sorted by `order` (all heading levels together).
23. The prompt version in the cache key is the file name plus a hash of the file, so an edited prompt file can
    never reuse old answers (the plan's rule "never edit, add v2" still applies).
24. The stop rule's 10 % is counted over the first 100 calls (`parse_error / 100` and `yes_evidence_missing / 100`),
    as the plan states; the rate among `yes` answers is reported next to it. Both limits are in config.
25. Every call's outcome is kept in `depends_within_judgements.jsonl` (also `no`), for the model check and review.

## G4 (DEPENDS across documents)

26. `prompts/def_use_extract_v1.md`: one call per section, at most `depends.max_terms` (10) terms per list; a term
    the model puts in both lists is kept only in `defines`.
27. Term normalisation for exact matching: NFKC, lowercase, markup and punctuation removed, whitespace collapsed,
    light English singular on the last word (same rule on both sides). `restart policy` and `restartPolicy`
    therefore do not match exactly; they can match through e5.
28. Near matches: e5 (`query: ` prefix) on the normalised terms; a used term matches a defined term when cosine
    >= `depends.term_match_min_cosine` (0.90, not tuned). Score = 1.0 for exact, cosine otherwise. Per
    (user, definer) pair the best term is kept; per user section the best `candidates_per_section` (5) definers,
    ordered by score, exact first, then `node_id`.
29. A section never pairs with a section in the same document (G3 covers those) and a used term that the same
    section also defines is skipped.
30. Reduction ratio = 1 − candidates / all ordered cross-document section pairs.
31. Ollama is asked to unload the LLM (`keep_alive: 0`) before e5 loads for the term embeddings.
32. The stop rule applies to the first 100 def-use calls (parse errors) and the first 100 counterfactual calls
    (parse errors, missing evidence). The post-G4 checkpoint (< 0.1 cross-document DEPENDS per section) exits with
    code 4 after all files are written.

## G5 (Neo4j Aura)

33. `related.load_criterion: "top_k:5"` is loaded into Neo4j (researcher, 2026-12-01); all RELATED edges stay in JSONL.
34. Nodes have labels `:DGNode` plus `:Document` / `:Section`; an index on `(:DGNode).run_id, node_id` serves the
    edge loading. Relationship types are the four edge types; `attrs` are flattened into relationship properties.
35. Reload of a run: `MATCH (n:DGNode {run_id}) DETACH DELETE n` in batches of 5,000. Every relationship joins two
    nodes of the same run, so this removes exactly that run and nothing else.
36. Checks after loading: node and edge counts per type equal the files (and the number created); no CONTAINS
    cycle (paths up to 30); every Section has exactly one CONTAINS parent; every DEPENDS has non-empty evidence.
    Example query: direct and two-hop dependents of the section with the most incoming DEPENDS.

## Model check (30 pairs)

37. The 10 G4-candidate pairs come from a candidates-only G4 run on all of `concepts/` with the dev model
    Qwen3.5-4B (`config/dev_concepts.yaml`, run `dev-concepts-01`; researcher, 2026-12-01). The model only chose
    which pairs are sampled; people give the labels. `g4 --candidates-only` stops before the counterfactual calls.
38. Groups: 10 G4 candidates (user -> definer), 10 G3 window pairs (one direction each, either way), 10 random
    ordered pairs of distinct sections from any page. Seeded per group; no pair twice; rows shuffled.
39. Sections under 20 tokens (`model_check.min_tokens`, e.g. title-only `_intro`) are left out of the sheet only.
40. The sheet shows both sections and the question, never the group or the matched term, so they cannot steer the
    label. The key is in `model_check/pairs.jsonl`. A sheet that already has labels is never overwritten.
41. `model_check/` is git-ignored except `report.md`: the labelled sheets are the gold set and need a backup
    outside Git. *(For the sheets, superseded by #49.)*

42. **Fix (bug in my first G4 version):** exact matches all score 1.0, and ties were broken by target `node_id`,
    so the 5 slots per section went to pages whose path sorts first (4 of the first 10 sampled G4 pairs pointed to
    `cluster-administration/manage-deployment.md`). Ties are now broken by the e5 cosine of the two sections
    (`embeddings.npy`, a G4 input in the plan), then `node_id`. Candidates keep `section_cosine`. G4 therefore needs
    G2 to have run. The model-check sheet was rebuilt before anyone labelled it.

43. Model-check variants live in `model_check.variants` (config). Run machine: A–D exactly as the plan's table, with
    model-card sampling; thinking variants get `max_tokens: 8192`, `num_ctx: 16384` so the thinking is not cut.
    Dev machine: `dev_off` / `dev_on` (Qwen3.5-4B) only to exercise the code.
44. Model-check scoring: positive = what the pipeline would turn into an edge (`yes` and both quotes found). A `yes`
    with a missing quote counts as negative. Human `unsure` or empty labels are not scored.
45. Stability repeats use `seed + repeat` and a `repeat` field in the request, so they get their own cache entries;
    repeat 0 is the same call as the pipeline and shares its cache.
46. Time estimate = mean seconds measured on the 30 pairs (and on the def-use calls for their A sections) × call
    counts from the run's own files (G3 window pairs, sections, G4 candidates). Marked as an estimate in the report.
47. `model_check/pairs.jsonl` is committed (ids and groups, no labels) so both machines use the same 30 pairs. *(70 pairs since #48.)*

48. **Plan change (user, 2026-12-01): model check grows from 30 to 70 pairs.** The first sheet had 3 `yes` out of 30
    (all G3 window pairs; G4 0/10, random 0/10), so precision and recall would rest on one or two pairs and the
    "precision < 0.6" stop rule could flip on a single pair. Batch 2 adds 20 G3 window pairs and 20 G4 candidates
    (no random: the pipeline never judges random pairs), seeded, never repeating a batch-1 pair, ids mc-31 onward,
    in its own `model_check/batch2_sheet.csv`; batch-1 pairs and labels are unchanged. `model-check-extend` builds it.
    Because groups are sampled at different rates, the report gives precision/recall per group as well as overall;
    the overall row is not a corpus-wide rate. The stop rule is still read from the overall precision, as in the plan.

49. **Change (user, 2026-12-02): the labelled sheets are committed** (`model_check/sheet.csv`,
    `batch2_sheet.csv`, `sheet_meta.json`), replacing the "back up outside Git" part of decision 41, so the run
    machine gets the gold labels with `git pull`. The labels and notes are the user's own judgements on public
    Kubernetes docs (no personal data). Per-reviewer copies (`sheet_<name>.csv`), `results/` and `report.json` stay
    local, so kappa appears only in a report written where those copies are (copy them to the run machine by
    hand if two reviewers label). Git history is now the backup; never rewrite those files without a new commit.
    `model-check-sheet` refuses to run once a later batch exists, since it would drop those pairs.

## Code structure (2026-12-02)

50. **Restructure (user-approved plan, no change to results).** The flat package became `core/` (pure logic),
    `infra/` (files, Ollama, e5, Neo4j), `pipeline/` (one module per stage plus shared helpers) and `model_check/`;
    imports point inwards and no stage imports another. Kept on purpose: CLI commands, flags and exit codes; every
    output file name and schema; the LLM request and cache key (pinned in `tests/test_llm_client.py`; a replay of
    G3 on `dev-pods-01` from a copy of the cache made 0 new calls and wrote byte-identical files); both prompt
    files; both fingerprint functions (unifying them would invalidate G1/G2 skip checks). Behaviour changes, all
    on error paths: HTTP 4xx from Ollama fails at once instead of after ~30 s of retries; a response without a
    `message` raises instead of becoming an empty answer; a misspelled config or model-check variant key is an
    error; Neo4j writes run as one managed transaction per batch. Details: `docs/audit_2026-12.md`.

## Masked links in text (2026-12-02)

51. **Masked links are removed from node text, not only from the edges (bug fix, changes results).** Up to `g1-v1`,
    G1 dropped the masked REFERENCES edges (decision 8) but copied `units.text` unchanged, so the hidden link's URL
    stayed in the text of its section and document: 9 of 9 masks in `dev-pods-01` and 150 of 150 in
    `dev-concepts-01` were visible to G2 (embeddings), G3/G4 (LLM prompts) and G5 (Neo4j). kms-dataset's
    `graph.apply_masks` states that experiments must build from the masked view. From `g1-v2`, G1 applies
    `core/masking.py`, the same rule as kms-dataset's `_remove_link` (the link becomes its anchor text, in the source
    unit and every ancestor), recomputes `content_hash` for changed text and keeps the dataset's `n_tokens` (counted
    on the unmasked text; *since #86 G1 counts the masked text itself*). A new G1 check, `masked_links_in_text`, stops the run if a masked URL is still in a
    node's text. Checked on the real data: 0 left in every config; the masked source-unit text equals
    `link_masks.jsonl` `masked_text` for all 388 masks. Effect: every run made before this fix has to be redone from
    G1 (177 node texts change on `concepts/`, 11 on `dev-pods-01`); G2 re-embeds, G3/G4 make new LLM calls only for
    pairs that include a changed section (the cache key holds the filled prompt), and G5 reloads.

## Redesign phase 1: ingest raw markdown (2026-12-02)

52. **The markdown parser moved into this repository; dataset rules became data.** Plan: `docs/redesign_plan.md`
    (user-approved: kms-dataset keeps raw markdown and evaluation data only; K8s as the T0 snapshot; ids must stay
    those of v0.2). kmsdata's `parse.py`, `mdtext.py`, `links.py` and `graph.build_edges` were ported nearly
    line by line into `core/markdown/` (dialect-free) and `core/dialects/hugo.py`; a plain `commonmark` dialect
    (file-path links) is the default for folders without `dataset.yaml`. Every K8s constant (scope exclusions,
    `content/en/`, `/docs/`, `kubernetes.io`, glossary folder, API-reference prefix, i18n file) is a field of
    `dataset.yaml` (`core/dataset_spec.py`); the draft for K8s is `docs/datasets/k8s-t0.dataset.yaml`.
    **Gate met:** `ingest` on `content/en/docs/` at `t0_sha` (736 files, exported with `git archive`) plus
    `i18n/en.toml` gives `documents.jsonl` (419), `units.jsonl` (19,433) and `edges.jsonl` (21,321)
    byte-identical to kms-dataset v0.2 (`depgraph parity-check`, exit 0). v0.2 quirks kept on purpose: no
    redirects (v0.2 looked for `static/_redirects.base`, which does not exist at T0; the file there is
    `static/_redirects`), i18n strings from T0, the URL index built from every markdown file under `docs/`
    including out-of-scope ones. Dropped: the `static_generated` link class (it only split unresolved links into
    two counters; edges are the same). New dependencies: `markdown-it-py` (was already locked at 4.3.0 through
    another package, same as kms-dataset) and `tiktoken` 0.14.0 (`n_tokens`, `o200k_base`; *removed by #86*). G0/G1 still read
    kms-dataset's processed files; switching them to the ingest output is phase 2. Two changes for datasets other
    than K8s (found by running the CLI): a leading UTF-8 BOM is dropped when a file is read (it hid `---` front
    matter, so the title was lost and the front matter became a section; K8s T0 has no BOM file, parity holds), and
    setup problems (no `docs/`, invalid or unreadable `dataset.yaml`, no document in scope) stop with a one-line
    `STOP:` message and exit code 2, before anything is written.

53. **G0 ingests raw markdown; G1 reads only the run's corpus (redesign phase 2).** The run config names a dataset
    folder (`dataset.root`: `docs/` + optional `dataset.yaml`) and an optional holdout file (`dataset.holdout`, the
    RQ1 link masks); `scope.include` (globs relative to `docs/`) replaces `scope.doc_prefix`. G0 runs ingest into
    `output/<run_id>/corpus/` and reports statistics from it; G1 reads that corpus and the holdout, never the dataset
    folder, and stops if the corpus is missing or was built from another `dataset.root`. G1's resume fingerprint
    hashes the corpus files and the holdout. Removed: `infra/dataset.py`, the `MANIFEST.json` checksum check (the
    corpus manifest records the sha256 of every input file instead), `paths.dataset`. Until kms-dataset v0.3 holds
    raw markdown (phase 3), the K8s T0 folder is built locally into `data/datasets/k8s-t0` (git-ignored; recipe in
    `docs/datasets/k8s-t0.dataset.yaml`), and the holdout still comes from
    `../kms-dataset/data/processed/k8s/link_masks.jsonl`. Gate: G1 `nodes.jsonl`, `edges_structural.jsonl` and
    `edges_out_of_scope.jsonl` byte-identical to the pre-switch `g1-v2` run for `dev-pods-01` (6 documents, 69
    sections) and `dev-concepts-01` (109 documents, 1,254 sections). G3 replay on `dev-pods-01`: the old and the
    new code make the same requests (18 cache hits, then the same first uncached request), so phase 2 changes no LLM
    call. The uncached calls come from decision 51 (masked links removed from 9 pods nodes' text), not from this
    change; they need Ollama once.

54. **The configs read kms-dataset v0.3; a real-page golden test replaces the v0.2 dependency (phase 4).**
    kms-dataset v0.3 (phase 3) holds raw markdown in `datasets/k8s-t0/` (`docs/` = the 419 knowledge-base pages,
    stored as their git blobs at T0, plus `dataset.yaml` and `_site/i18n/en.toml`) and evaluation data in `eval/`;
    its code is at tag `v0.2` / branch `legacy/kmsdata`. Ingest of that folder equals the v0.2 corpus in every
    field and id (419 documents, 19,433 units, 21,321 edges). Only the 419 pages are stored, not all 736 files of
    `content/en/docs/`: the corpus is the same, and links to pages outside the knowledge base become unresolved
    (698 instead of 151) instead of out-of-scope. All three configs now use `dataset.root:
    ../kms-dataset/datasets/k8s-t0` and `dataset.holdout: ../kms-dataset/eval/k8s-t0/rq1/link_masks.jsonl`; the
    local `data/datasets` copy and `docs/datasets/k8s-t0.dataset.yaml` are gone. `tests/test_golden_k8s.py`
    ingests 13 real pages (13 shortcode kinds, tabs, mermaid, figure, glossary tooltips, an HTML link, one CRLF
    page; 950 units, 976 edges) and compares with `tests/fixtures/golden/k8s/`, which was checked against v0.2
    when written: documents and units equal v0.2's records for those pages, edges equal v0.2's edges with both
    ends in the fixture. `parity-check` stays as a general tool. Fixture files keep their bytes (`-text`).
    Gate, `dev-pods-01` g0→g5 from kms-dataset v0.3 (2026-12-02): G1 files byte-identical to the pre-switch
    `g1-v2` run; G3 510 calls, all cached (0 new); G4 48 new calls (the first G4 since decision 51 changed 11
    nodes' text), 191 candidates, 5 cross-document DEPENDS = 0.0725 per section, so the post-G4 checkpoint (0.1)
    is still not met (exit 4, as before); G5 loaded 6 Document + 69 Section nodes, 69 CONTAINS, 22 REFERENCES,
    258 RELATED, 37 DEPENDS, all checks passed.

55. **kms-dataset: one folder per dataset (`kubernetes/`), version label v0.1, no new tag.** Phase 3 split the data
    by kind (`datasets/k8s-t0/` for markdown, `eval/k8s-t0/` and `eval/external/` for evaluation data), which
    spread one source over two trees. The researcher asked for one clearly named folder per dataset, so a new
    dataset is just a new folder: `kubernetes/` holds `dataset.yaml` (name `kubernetes`, `id_prefix` unchanged, so
    ids are unchanged), `docs/` (419 raw pages), `_site/` and `eval/`; `wikicontradict/eval/` and
    `text2kgbench/eval/` hold the external sets. Ingest reads only `docs/` and `_site/`, so `eval/` inside the
    dataset folder never reaches the graph. Paths in `incoming_documents` were rewritten to `kubernetes/docs/`
    (3,802 in 890 files; the set of referenced paths that do not exist, i.e. new-document targets, is unchanged).
    Raw `*/docs/**` and `*/_site/**` keep their source bytes (`-text`). The layout is labelled v0.1 (in
    preparation); no `v0.3` tag was made and the existing `v0.1`/`v0.2` tags are untouched; the kms-dataset work
    branch is `redesign/raw-markdown`. The five `annotation/*/review.html` forms (JavaScript the reviewers used to
    enter labels) stay as part of the annotation record. Configs: `dataset.root: ../kms-dataset/kubernetes`,
    `dataset.holdout: ../kms-dataset/kubernetes/eval/rq1/link_masks.jsonl`; existing corpora must be rebuilt
    once with g0 (the corpus records the dataset folder it was built from).

56. **Test runs use their own dataset folder, `kubernetes_test/`.** At the researcher's request, kms-dataset has a
    second folder with only the 6 pages of `concepts/workloads/pods/`, copied byte for byte at the same paths (same
    ids), with the same `dataset.yaml` except `name`. `config/dev.yaml` (`dev-pods-01`) now reads it with
    `scope.include: ["**"]`; the holdout stays `kubernetes/eval/rq1/link_masks.jsonl` (only the masks whose source is
    in these pages apply: 9). Checked: G1 `nodes.jsonl` and `edges_structural.jsonl` are byte-identical to the run on
    the full `kubernetes/` folder. `edges_out_of_scope.jsonl` drops from 34 to 0: links to pages outside the test
    folder are now unresolved at ingest (95 unresolved links) instead of out of scope; that file is not loaded into
    Neo4j. G0 is much faster (6 pages instead of 419). `dev_concepts.yaml` and `run.yaml` still read `kubernetes/`.

57. **LLM endpoint from `.env`; a second wire format for OpenAI-compatible servers.** The service runs on the Mac
    and the LLM may sit on another machine reached over VPN, served by an OpenAI-compatible server. `LLM_API`,
    `LLM_BASE_URL`, `LLM_MODEL` (repo `.env` first, then the shell, as for the Neo4j keys) replace `llm.api`,
    `llm.base_url`, `llm.model` in `load_config`, so every caller (G3, G4, model check, G0/`check-llm`) reads one
    setting; the names used are recorded as `env_overrides` (never the values). `llm.api: openai` posts to
    `<base_url>/chat/completions` (base_url ends in `/v1`) with `temperature`, `top_p`, `top_k`, `seed`,
    `max_tokens` and `chat_template_kwargs.enable_thinking`; `num_ctx` cannot be sent, so the server's context
    length must be set to at least `llm.num_ctx` (decision 19 still holds for Ollama, which stays on its native
    API). The cache key gets `api` only for non-Ollama servers, so existing Ollama caches stay valid, and never
    the URL, so moving a server keeps the cache. Connect timeout (`connect_timeout_s`, 10 s) is separate from the
    generation timeout (`timeout_s`), and `max_attempts`/`retry_backoff_s` moved from code constants into the
    config; an unreachable server ends a stage with exit 2 and a message naming the URL, the VPN and
    `LLM_BASE_URL`. No API key: the server needs none (researcher, 2026-12-02). Superseded on the key by 58.

58. **LLM API key from `.env`, sent in a configurable header.** The OpenAI-compatible endpoint now needs a key in
    header `x-bf-vk` (researcher, 2026-12-03). `LLM_API_KEY` (repo `.env` first, then the shell) is read by
    `llm_api_key()` when an HTTP client is built and never enters `Config`, so `runs/<run_id>/config.json`,
    `env_overrides` and `check-llm` output never hold it (`check-llm` reports only `auth`: the header name).
    The header name is `llm.api_key_header` (yaml; `x-bf-vk` in all three configs, default `Authorization`, which
    sends `Bearer <key>`), overridable per machine with `LLM_API_KEY_HEADER`. No key set → no header sent, so local
    Ollama is unchanged. The key is not in the cache key: it does not change answers. A 401/403 from the models
    list names `LLM_API_KEY` in the error.

59. **OpenAI-compatible servers only; Ollama's native API removed** (user decision, 2026-12-06). From now on every
    LLM call goes to a local or VPN OpenAI-compatible server (vLLM, llama.cpp server, LM Studio) at `LLM_BASE_URL`,
    so the second wire format is gone. This supersedes 19 (native `/api/chat`), 20 (Ollama's `think` switch) and
    31 (`keep_alive: 0` unload before e5), and amends 57. It removes `llm.api`, `LLM_API` and `llm.num_ctx` (and
    `num_ctx` in the model-check variants). A yaml that still has them fails validation. A leftover `LLM_API` in
    `.env` is ignored. The configs default to `base_url: http://localhost:8000/v1`. It also removes `/api/tags`,
    `/api/generate`, `LLMClient.unload()` and `model_digest()`. Thinking is still switched with
    `chat_template_kwargs.enable_thinking` (+ `reasoning_effort`).
    Cache: the key keeps `api: "openai"` but no longer has `num_ctx`, so every earlier entry misses once. This
    applies to Ollama entries and to OpenAI entries made under 57 (the dev machine had no `cache/`). Memory: nothing
    asks the server to unload before G4 embeds terms with e5. If the LLM server shares the GPU with e5, stop it
    for that step or set `embedding.device: cpu`. The context length is a server setting: set it to at least 8192
    (the longest G3 pair is about 4.4k tokens). The model names in `config/*.yaml` and the variants are still Ollama-style
    tags. Before running, replace them with the names the server lists under `GET <base_url>/models`.

60. **Stop rule on short steps, whole JSON summary, exit code 2 for missing inputs** (user decision, 2026-12-06,
    items D1-D3 of the architecture refactor). (1) The first-calls stop rule (#24, #32) was checked only at call
    `depends.stop_check_calls` (100), so a step with fewer calls (G4 def-use on a small subset, few G4 candidates,
    a small G3) was never checked. It is now checked after `min(calls in the step, stop_check_calls)` calls;
    `after_calls` / `checked_after` in the stats record that number. Runs with at least 100 calls in every step are
    unchanged. (2) The CLI printed the stage summary cut at 6,000 characters (parity-check at 20,000), which left
    invalid JSON on stdout; both are printed whole. (3) A plain `DepgraphError` (no config given, an earlier stage
    has not run, unknown model-check variant, labelling-sheet guards, an invalid RELATED load criterion) exits with 2
    instead of 1, like the other setup problems. G1's graph checks failing is a failed check and exits with 3, like
    G5's checks. Nothing exits with 1 any more except an uncaught bug (traceback).

61. **One file per stage; parity-check and the model check code removed** (user decision, 2026-12-06). The code had
    44 files in core/ infra/ pipeline/ model_check/ for six stages, so reading one stage meant opening up to nine
    files. Now `src/depgraph/` has one module per stage (g0_corpus ... g5_neo4j) holding its own helpers (link
    masking in G1, term matching in G4), a few shared modules (files, common, schemas, llm, depends, embedding,
    related, neo4j_store, envcheck) and `ingest/` for G0's markdown parsing: 26 files. Code was moved, not changed:
    g0-g4 outputs are byte-identical and the LLM cache keys are unchanged. `parity-check` (the v0.2 migration gate)
    is gone; the golden test compares the corpus files directly. The model check code (sheet, variant runner,
    report; decisions 38-50) is gone; its gold labels and report stay in `model_check/` as records. A run config
    that still has a `model_check:` section or `paths.model_check` no longer loads (exit 2, "Extra inputs are not
    permitted"): delete those two keys from machine-local copies.

62. **Stages on top, `core/` and `shared/` below; run file names in one place** (user decision, 2026-12-07). Opening
    `src/depgraph/` now shows only `cli.py` and the six stage files. `core/` holds the foundation every module
    builds on (`config.py`, `errors.py` and the new `layout.py`); `shared/` holds what the stages share (files,
    schemas, common, llm, depends, embedding, related, neo4j_store, envcheck, ingest/). One stage is still one file
    (decision 61). Alongside the move: (1) `layout.py`'s `RunLayout` (`cfg.layout`) names every file of a run under
    `output/<run_id>/`, so the 30-odd file-name strings that tied the stages together are gone; G5 reads its edge
    files from it (`edge_files()`). (2) `files.py` no longer imports the run config: the run record (`record_stage`,
    `git_info`) moved to `shared/common.py`, so `schemas.py` and the markdown parser no longer pull in the config.
    (3) The stop rule (`stop_check_at`, `stop_rule_hit`) moved from `common.py` to `depends.py`, and G4's def-use
    step uses it and `usage_stats()` instead of its own copies. The rule compares the rate rounded to 4 decimals,
    as G3 and the G4 counterfactual step already did; with `stop_max_rate` 0.10 and at most 100 checked calls it
    decides exactly as before. `tests/test_architecture.py` checks the layout, the import rules and that no stage
    spells a run file name. Code was moved, not changed: a G0-G4 replay on `dev-pods-01` (real ingest and e5, a
    deterministic fake LLM server, two stop limits so the stop paths run too) gives the same 31 files before and
    after, apart from timings and timestamps; output file names, stats keys and LLM cache keys are unchanged.
    Python code importing the old paths (`depgraph.config`, `depgraph.llm`, ...) must use `depgraph.core.*` /
    `depgraph.shared.*`.

63. **Your own markdown in `data/`; clearer ingest errors** (user decision, 2026-12-07). The user wants to build
    graphs from markdown kept in this repository instead of the kms-dataset clone. `data/` at the repo root is an
    ordinary dataset folder (`data/docs/**/*.md`, optional `data/dataset.yaml`; the user chose this over `.md`
    files directly in `data/`, so the parser and the dataset contract are unchanged) and `config/data.yaml`
    (`run_id: data-01`, no holdout, `scope.include: ["**"]`, other values as `dev.yaml`) reads it. Everything in
    `data/` except `data/README.md` is git-ignored (user decision: the content may be private). The K8s configs are
    unchanged. Ingest errors are now clearer: a missing dataset folder says "folder does not exist" (it used to
    say "no docs/ folder"), a `docs/` without `.md` files says "no .md files under ..." (it used to say "no documents
    in scope"), and a file that cannot be read stops with "cannot read <file>" and exit 2 (it used to give a traceback).

64. **Graph viewer: separate read-only package `depgraph_viz` + React frontend in `web/`** (user decision,
    2026-12-07). The user wants to explore G5's graphs in a web app (zoom/pan/drag, colours per label and type,
    properties on click, search, filter, expand). Stack chosen by the user: FastAPI + React/TypeScript (Vite,
    Cytoscape.js with fcose, TanStack Query). The backend lives in `src/depgraph_viz/`, not in `depgraph`, because
    `depgraph` holds only the CLI, the stages, `core/` and `shared/` (#61, #62); it reuses `load_credentials` and
    `EDGE_TYPES` from `shared/neo4j_store.py`, and nothing in `depgraph` imports it. It only reads: fixed,
    parameterised Cypher scoped by `$run_id` (a test fails on any write clause), relationship types and labels
    checked against the schema before use, capped limits, READ routing. There is no free-form Cypher endpoint
    (Neo4j Browser exists for that). Credentials stay on the server (`.env`). Default bind 127.0.0.1:8765 (8000 is
    the LLM server's port in `config/*.yaml`). Large runs open as their Document nodes when a run has more than
    300 nodes. FastAPI/uvicorn are the optional extra `viz`. npm 10 cannot resolve vitest 4's optional peers, so
    `web/.npmrc` sets `legacy-peer-deps`. Guide: `viz/README.md`.

65. **Graph viewer on Vercel: root `index.py`, slim `requirements.txt`, `vercel.json`** (requirements.txt replaced by #66) (user decision, 2026-12-07).
    The user wants the viewer deployable on Vercel. Vercel's Python runtime finds a top-level `app` in a root-level
    `index.py`, which puts `src/` on `sys.path` and calls `create_app()`; nothing in `depgraph_viz` changed except a
    comment. `requirements.txt` pins only what the viewer imports (fastapi, neo4j, pydantic, python-dotenv, 17 MB
    installed) so the deployment does not carry the pipeline's transformers / numpy stack; the pins follow
    `uv.lock`. The frontend is built into `public/` (`npm run build:vercel`), which Vercel serves from its CDN, and
    `vercel.json` repeats the app's CSP and security headers for those files (a test keeps the CSP equal and the
    pins equal to `uv.lock`). Credentials are Vercel environment variables: `load_credentials` already falls back
    to `os.environ` when there is no `.env`. Vercel deployments are public by default, so the viewer README requires
    Deployment Protection and a read-only Neo4j user before deploying. Not verified on Vercel itself: which file
    Vercel installs when both `pyproject.toml` and `requirements.txt` exist (its docs do not say); the first build
    log must show `requirements.txt`. Guide: `viz/README.md`, "Deploy on Vercel".
66. **FastAPI is a base dependency; `requirements.txt` removed** (user decision, 2026-12-07). The first Vercel
    deploy showed `Installing required dependencies from uv.lock`: with `pyproject.toml` present Vercel ignores
    `requirements.txt` and installs the base dependencies only, without extras. FastAPI was in the `viz` extra, so
    the function failed to import (500 `FUNCTION_INVOCATION_FAILED` on every path) and Vercel's FastAPI static-file
    collection, which imports the app, failed too, so `public/` was not served. FastAPI moves to the base
    dependencies (a few MB for every install); uvicorn, only needed to serve locally, stays in `viz`. The Vercel
    bundle now also carries the pipeline's base packages (transformers, numpy; no torch). A test keeps FastAPI in
    the base dependencies.
67. **Vercel: the frontend is the app's StaticFiles mount (`web/dist`), not `public/`** (user decision, 2026-12-07).
    With FastAPI installed the second deploy served the API (`/api/health` ok, Neo4j reachable) but `/` and
    `/assets/*` were FastAPI 404s: the `public/` folder written by the build was not served. Vercel's FastAPI preset
    promotes the files of the app's own `StaticFiles` mounts to its CDN, so the build now runs the normal
    `npm run build` into `web/dist`, which `create_app` already mounts at `/`; the `build:vercel` script is gone.
    `web/dist` stays in the function bundle (only `web/node_modules` and `web/src` are excluded), so the app can serve
    the files itself if the CDN does not.

68. **A third node type, `Passage`** (user decision, 2026-12-08; plan: `docs/passage_plan.md`). 12 of the 69 dev
    sections exceed e5's 512 tokens and lose their tail in G2. Each section's own blocks are packed into passages
    (`:DGNode:Passage`, id `<section_id>#psg<k>`) in a separate class `Passage` (schemas.py), written by G1 to
    `passages.jsonl`. `nodes.jsonl`, `edges_structural.jsonl`, the section embeddings, `RELATED`, G3 and G4 are
    unchanged, so G2-G4 resume from their caches. The id depends on order: compare passages by `content_hash`.
69. **Section -> Passage uses the existing `CONTAINS`, with `method: passage-v1`** (user decision, 2026-12-08).
    No `HAS_PASSAGE`. Rule everywhere: a query or check that follows `CONTAINS` names the target label; graph
    quality metrics (RQ4) and the updated-vs-rebuilt comparison (RQ3) leave out edges whose target is a Passage,
    which are deterministic and would inflate the scores. These edges live in `edges_passage.jsonl`, not in
    `edges_structural.jsonl`, and G1 stats count them apart (`passage.edges`).
70. **`NEXT_PASSAGE` orders passages within one section only** (user decision, 2026-12-08). Appended to `EdgeType`
    (so to `EDGE_TYPES`); `DEPENDS`, `REFERENCES` and `RELATED` stay at the Section level (decision of 1 Dec).
    G5 loads `passages.jsonl` as `:DGNode:Passage` and reads `CONTAINS` from both `edges_structural.jsonl` and
    `edges_passage.jsonl`; it reads `CONTAINS` back by target label and adds two checks
    (`passages_without_one_section_parent`, `next_passage_across_sections`). A run without `passages.jsonl` loads
    as before. dev-pods-01 in Aura: 132 Passage, CONTAINS 69 to Section + 132 to Passage, NEXT_PASSAGE 65.
71. **Chunker `passage-v1` and its defaults** (user decision, 2026-12-08; target 256 chosen by the researcher, 40
    proposed, neither measured yet). No LLM, no overlap, never across a section. A paragraph ending in ":" stays
    with the next block; a group over `max_tokens` (default `embedding.max_tokens`) is split back into blocks and a
    block still over it by kind (list items, table rows, code lines, sentences), then words, then characters; groups
    are packed greedily to `target_tokens`; a last passage under `min_tokens` joins the previous one if it fits.
    The budget is e5 tokens on `heading path + blank line + text` (`heading_prefix`); `text` holds no heading.
    Table pieces do not repeat the header (no repeated text). G1 checks: one Section parent per passage, one
    `NEXT_PASSAGE` chain per section, every block in exactly one passage unless split, the passages cover the
    section's own text (whitespace removed), none over `max_tokens`, no masked link left. G1 is now `g1-v3`.
    dev-pods-01: 132 passages (median 1 per section, max 8), e5 tokens median 186, max 508; 2 blocks split.
72. **Graph viewer: Passages hidden by default and loaded on demand** (researcher, 2026-12-08: hide by default).
    `/api/graph` without `labels` returns Document and Section only, so a run's overview and its 300-node cap are
    as before; search leaves Passages out (a passage's text is part of its section's, so the section is found);
    the frontend starts with the Passage label off and sends the visible labels when expanding a node (as it already
    did for relationship types), so Passages are fetched only once the label is on. Passage titles are
    `psg<k> · <heading>`. Every node is a circle, sized Document 44 px > Section 20 px > Passage 10 px (user, 2026-12-08); Passages are pink, `NEXT_PASSAGE` a dotted line. The node detail's degree
    still counts CONTAINS to Passages together with CONTAINS to subsections.
73. **Document nodes store no text** (user decision, 2026-12-08). A Document's `text` was the whole page, the same
    words a third time beside its Sections and Passages, and nothing read it: G2 embeds Sections only, `page_title`
    uses `heading_path`, the LLM prompts hold Section text. `Node.text` is now `None` for a Document (schema-checked)
    and absent in Neo4j; its `content_hash` (of the masked page) and `n_tokens` stay, so a changed page is still
    detected. G2's fingerprint covers Sections only, so G2-G4 resume without re-embedding or new LLM calls.
    G1 is `g1-v4`. dev-pods-01: nodes.jsonl 207 KB -> 123 KB; only the 6 Document rows changed. In the viewer a
    Document has no text preview and is found by heading or id only.
74. **Passage masking and coverage fixed on the full `concepts/` scope** (found by /verify, 2026-12-08). Three
    cases that dev-pods-01 did not have. (a) `masked_texts` removes every copy of a masked URL from the source's
    ancestors, so a sibling block that links the same URL lost the link in its Section's text but kept it in its
    passage (4 masks): passages now remove the masked hrefs from every block of the source's ancestor sections,
    and the leak check scans all passages of those sections. (b) A block-less `_intro` of an `_index.md` page gets
    the page title as text from ingest (11 sections): a section with no blocks must have no passages, and there
    is no body to cover. (c) An HTML comment right above a heading (`<!-- overview -->`) makes ingest repeat the
    heading as a paragraph block (1 section): coverage also accepts the passages equal to the whole Section text.
    Ingest is unchanged (it must match v0.2). G1 is `g1-v5`. concepts (dev_concepts.yaml scope): 2,006 passages,
    802 NEXT_PASSAGE, 37 blocks split, e5 tokens median 176 / max 508, 50 sections without a passage; all checks 0.
75. **Code-review fixes to the Passage layer; chunker `passage-v2`** (/code-review, 2026-12-08; user: fix all).
    (a) Masked links: a dataset REFERENCES link with the same `raw_link` as a mask, from a block of one of the
    mask source's ancestor sections (or from such a section), is dropped like the masked link
    (`references_masked_sibling_removed`); its Section text has already lost the link (#74), and keeping it put
    the held-out (source section, target section) pair back into the graph. Links from other sections stay.
    (b) `passage-v2`: pieces of one split block packed into one passage are joined with the separator they were
    cut on (a line for list items, table rows and code lines), not a blank line, so a table stays one table;
    `min_tokens` counts the tail's own text (the model's prefix and special tokens left out, as the heading path
    already was). (c) Coverage accepts passages holding the heading line only when the section's first block is
    that heading line (#74 c), not for every section. (d) Viewer: expand waits for the run's schema and counts
    new nodes against the graph including overlapping expands. G1 is `g1-v6`. dev-pods-01 unchanged (22
    REFERENCES, 132 passages). concepts: REFERENCES 528 -> 526 (6 sibling links), passages 2,006 -> 1,997, 793
    NEXT_PASSAGE, e5 tokens median 176 / max 508; all checks 0. Aura still holds dev-pods-01 as `passage-v1`.
76. **G5 over the HTTP Query API when Bolt is blocked** (user, 2026-12-08). A TLS-inspecting proxy (Zscaler) on
    the corporate network lets HTTPS on 443 through but closes Bolt on 7687 during its handshake ("closed with
    incomplete handshake response" for both `neo4j+s` and `bolt+s`), while TLS itself verifies. `NEO4J_URI=https://
    <host>` (optionally `/db/<database>`, default `neo4j`) now makes G5 and G0's Neo4j check send the same Cypher to
    Aura's Query API (`POST /db/<database>/query/v2`, Basic auth) through `shared/neo4j_http.py`; any other scheme
    keeps the official driver. Each query is one request in its own implicit transaction, and every G5 write is one
    query per batch, so a batch still commits or fails whole (#2). A request that never reached the server, or a
    `Neo.TransientError`, is tried up to 3 times; one that may have reached it (read timeout, dropped connection) is
    not, so a batch cannot load twice. 401 / 403 map to the driver's AuthError and an unreachable host to
    ServiceUnavailable, so G5's messages are unchanged. TLS uses `ssl.create_default_context()`, which reads
    `SSL_CERT_FILE` like the driver. The graph viewer (`depgraph_viz`) still uses Bolt.

## Document upload (2026-12-09)

Plan: `docs/upload_plan.md`. The researcher agreed the table in its section 1 and chose the first option of each
open question in its section 8 (2026-12-09).

77. **Document versions live in the graph as metadata** (researcher, 2026-12-09; plan 8.1 option a). A fourth node
    type, `Version` (`:DGNode:Version`, id `<doc_id>@v<4 digits>`), one per stored version of a document, in a class
    of its own (schemas.py) like `Passage`. `HAS_VERSION` (Document -> every Version) and `SUPERSEDES` (newer ->
    previous) are appended to `EdgeType`, with `method: version-v1` and no `attrs`. Sections and Passages belong to
    the current version only; older text is read from `data/_kb/history/` (`history_path`). The source of truth is
    `data/_kb/versions.jsonl` (`dataset.versions`), written by `depgraph-upload`; G1 turns it into
    `versions.jsonl` and `edges_version.jsonl` under the run, so `nodes.jsonl` and the G2-G4 fingerprints do not
    change. Rule (after #69): graph-quality metrics (RQ4) and the updated-vs-rebuilt comparison (RQ3) leave out
    `HAS_VERSION` and `SUPERSEDES`, which are deterministic.
78. **The uploader always states the document type; the system's guess is kept apart** (researcher, 2026-12-09).
    Every file needs `upload_as` (`new_knowledge` or `existing_knowledge_update`; `initial` for the versions made by
    `depgraph-upload init`); `detected_as` is what the path and sha256 suggest. Neither is used to classify the
    change as addition, replacement or conflict (later research work).
79. **Upload in two rounds; DEPENDS of changed sections leave the graph until the DEPENDS round** (researcher,
    2026-12-09; plan 8.2 option a). The upload round runs G0, G1, G2, G5 without the LLM; then every DEPENDS edge
    with an endpoint among the added, changed or removed sections is dropped from the DEPENDS files, the sections
    go to `pending_sections` and the knowledge base is `depends_pending`. A DEPENDS round (G3, G4, G5 on the whole
    corpus, LLM server on) covers every pending upload; the LLM cache answers unchanged pairs.
80. **G4 exit code 4 stops a DEPENDS round for a person to decide** (researcher, 2026-12-09). The job waits in
    `needs_decision`; G5 runs only after "load", "rollback" restores the files. On the six-page dev corpus G4 is
    below the 0.1 checkpoint, so this is expected on most rounds there.
81. **Limits and the `depgraph_upload` package** (researcher, 2026-12-09; limits chosen by the designer). 5 MB per
    file, 50 files and 50 MB per job, all in the new `upload` config section (off unless `upload.enabled`, on only in
    `config/data.yaml`, so `kms-dataset` is never written). The code is a separate package beside `depgraph_viz`
    that imports only `depgraph.core` and `depgraph.shared` and runs stages as subprocesses of the `depgraph` CLI.
    Its state lives in `data/_kb/` (lock, versions, jobs, history), which G0 never reads.
82. **The 445-event evaluation runs the DEPENDS round after every document only in the phase-8 experiment**
    (researcher, 2026-12-09; plan 8.3 option a), which compares memoized rebuild with local update.
83. **Design of the phase-8 experiment** (researcher, 2026-12-09; `upload_experiment_plan.md` section 9, option a or
    b as recommended on each). Events run independently from T0 with a rollback after each, plus one cumulative
    sequence of events whose destinations do not repeat. The local-update code (mode B) lives in
    `experiments/upload_modes/`, outside `src/`, because it calls G2 / G4 internals that `depgraph_upload` may not
    import. The cost of a full rebuild without cache (mode C) is estimated from the base build's stats, not run.
    The base is `concepts/**` as in `run-concepts-01`: 28 dev events (20 new, 8 updates). Which machine runs it is
    decided before the run.

## Impact finding (2026-12-11)

Plan: `docs/impact_eval_plan.md`. Code: `experiments/impact/` (not installed).

84. **How impact finding is measured** (designer, 2026-12-11; to be confirmed by the researcher, plan section 6).
    Task: an incoming document and the knowledge base before the upload -> sections of OTHER documents, ranked.
    Labels: `must_flag_units` lifted to their sections; sections of the destination page are never candidates;
    events without labels (32 additive, 5 git on dev) are counted, not scored. The whole knowledge base (419 pages,
    4,158 sections), not `concepts/`, because most labels of `concepts/` events lie outside it. Scores per event:
    recall@k, precision@k, doc_recall@k (k = 5, 10, 20, 50), reciprocal rank; means over events with a 95 %
    bootstrap interval (seed 13), split into all, human-checked and event type. Only `dev` chooses methods and
    settings; `test` is not run until the researcher says so. Base run `exp-impact-01`
    (`config/exp_impact.yaml`): scope `**`, no holdout, passages off (4 sections of `tasks/` fail G1's passage
    coverage check on Hugo shortcodes; passages are not used here, and the fix is a stage change left for later).
    Methods: BM25; e5 with G2's section vectors and the query cut into heading / 512-token pieces (best piece);
    RRF of the two (k = 60); graph expansion from a base method's top n over REFERENCES (walked backwards), RELATED
    (`top_k:5`, both ways) and DEPENDS (backwards, once G3 / G4 exist), base scores min-max normalised over the
    candidates so `decay` means the same for every base.
    First dev result (2026-12-11, `impact_eval_plan.md` section 8): RRF / diff recall@10 0.641 is the strongest
    baseline; no graph variant on the pre-upload graph beats it (best equal; high decay with RELATED hurts).
    Seeding also from the destination page (researcher's choice, 2026-12-11; method `dest`, plan section 9) and a
    `sum` combination next to the plan's `max`: best dev recall@10 0.667 (rrf + RELATED, 5 seeds, 2 hops, sum),
    +0.026 paired over rrf; chosen from 288 settings on dev, so to be confirmed on test with the settings fixed first.
    Test run (researcher's go-ahead, 2026-12-11; settings fixed in plan section 10 before the run, run once): rrf /
    diff recall@10 0.739; the fixed graph method 0.744, paired +0.005 (-0.013..+0.024), not a difference. The dev gain
    did not replicate; on this data the pre-upload graph does not beat RRF(BM25, e5). `test` is not used to tune.

## Embedding model (2026-12-14)

85. **Qwen/Qwen3-Embedding-8B replaces intfloat/multilingual-e5-large** (user, 2026-12-14). Pinned to HF commit
    `1d8ad4c`. Run in-process with sentence-transformers as before (last-token pooling from the model's own
    config), 4096-dim vectors, `max_tokens` kept at 512 so G1 passages stay comparable (the model takes 32k).
    Prefix: the model is instruction-aware; G2 (section to section) and G4 (term to term) are symmetric, so one
    instruction goes on both sides: `Instruct: Given a documentation passage, retrieve passages about the same
    topic\nQuery: `. Development and running are separate machines, and the 8B model does not fit the dev GPU
    (6 GB), so nothing assumes the machine: `embedding.device` defaults to auto (`null`), `embedding.dtype` is new
    (configs: `bfloat16`, ~16 GB of weights), and `EMBEDDING_DEVICE` / `EMBEDDING_DTYPE` / `EMBEDDING_BATCH_SIZE`
    override them like `LLM_*` (README, Run machine requirements). dtype joins the embedding cache key; model and
    revision were already in the cache key and the G1 / G2 fingerprints, so old e5 vectors are never reused.
    The RELATED edge `method` is now `embedding_cosine_topk`; the impact method `e5` is now `embed` (old result
    folders keep the old name). `sentencepiece` (e5's XLM-R tokenizer) is dropped; `transformers>=4.56`.
    Open: `related.thresholds` and `depends.term_match_min_cosine` were calibrated on e5 cosines (0.72-1.0); they
    are kept until G2's histogram on the run machine gives Qwen3 values. Impact numbers in #84 are e5 numbers.

## Token counting (2026-12-14)

86. **One tokenizer: the embedding model's; tiktoken removed** (user, 2026-12-14, "Option B"). Before, `n_tokens`
    was tiktoken `o200k_base` on the unmasked text (ingest, copied by G1), while truncation and passage budgets used
    the embedding tokenizer, and G0 compared the tiktoken count with `embedding.max_tokens`. Now:
    - Ingest writes no token counts (`ingest-v2`): it stays tokenizer-free, so `depgraph ingest` and the upload
      preview need no model. kms-dataset parity (decisions 52, 54) is now "every field except `n_tokens`"; the
      golden fixtures were regenerated and checked equal apart from that key. `dataset.yaml: tokenizer` is accepted
      and ignored (kms-dataset still sets it).
    - G1 (`g1-v8`) counts the masked text it stores with the embedding tokenizer (tokenizer files only, the cached
      `embedding._tokenizer`): `n_tokens` = the text alone, no special tokens (Document, Section, Passage);
      `n_tokens_embed` = what the model is given, `embedding.prefix` + text (+ heading path for passages) + special
      tokens (Section, Passage; None for Document). `truncated_for_embedding` = `n_tokens_embed > max_tokens`.
    - G0 reports one `tokens` block from the embedding tokenizer, before masking (a stage may not import G1's
      masking); only `n_tokens_embed` is compared with `max_tokens`. Without the tokenizer (`--no-env`) it reports
      `tokens: null`. `n_under_20` (decision 39) now counts Qwen tokens.
    - Truncation is reported, never silent: G1 counts the flagged sections, G2 (`g2-v3`) lists
      them (`truncated_sections`, with `n_tokens_embed`) and logs a warning. `max_tokens` (512) and section-level embedding are unchanged.
    - Splitting (`passage-v3`): structure first (lead-in groups, list items, table / code lines, sentences incl.
      `。！？`), then whitespace, then token windows at the tokenizer's token starts that keep graphemes whole
      (combining marks, ZWJ sequences, skin tones, Thai SARA AM and leading vowels), longest window that fits by
      binary search. Character splitting is gone, and every cut keeps the original characters (whitespace was
      replaced by one space before). The impact experiment's query splitter falls back to the same token windows,
      so no query piece is truncated. No Thai word segmenter (PyThaiNLP): token boundaries were enough.
    - A literal special-token string in content (`<|endoftext|>`) counts as that special token, which is what the
      model sees. LLM token usage stays as the server reports it; there is no LLM tokenizer.
    - `n_tokens` in runs built before `g1-v8` (and in Neo4j loads of those runs) is tiktoken `o200k_base`; it is not
      comparable with the embedding-tokenizer counts of later runs.
87. **`embedding.max_tokens` 512 -> 4096: sections are embedded whole** (user, 2026-12-14). Measured with the
    embedding tokenizer (`n_tokens_embed`, prefix and special tokens included) on the K8s knowledge base (4,158
    sections): p50 149, p90 510, p99 1,447, p99.5 2,025, max 8,959; over 512: 411 sections (10 %), over 2,048: 20,
    over 4,096: 3, over 8,192: 1. `data/` (69 pods sections): max 1,115. 4096 is the smallest power of two that leaves
    only a handful truncated (still listed in G2's `truncated_sections`); the model takes 32k, the model card's
    examples use 8192. sentence-transformers sorts texts by length, so only the long sections' batches cost more;
    `EMBEDDING_BATCH_SIZE` is the lever on out-of-memory. Changed in `run`, `data`, `dev*` configs only:
    `exp_impact.yaml` (and `exp_upload_modes.yaml`, removed by #132) keep 512 so their recorded results (#84) can be
    rerun as they were.
    `passage.max_tokens: 512` is now set explicitly, because the passage cap falls back to `embedding.max_tokens`:
    passages stay as before. Model settings are in the G1 / G2 fingerprints, the embedding cache key and G4's
    `load_section_embeddings` check, so G1, G2, G4 and G5 rebuild and no 512-token vector is reused. Open, as in
    #85: `related.thresholds` and `depends.term_match_min_cosine` were calibrated on e5 cosines and should be
    rechecked on the first full G2 run. Also: a tokenizer that cannot load (offline, no cache) now stops with a
    `STOP:` setup error (exit 2) instead of a traceback.

## Graph review (2026-12-14)

88. **Fewer useless candidates for G2 / G3 / G4** (user-approved review plan, 2026-12-14; goal: the graph must beat
    RRF on the impact task, #84). Found in `data-01` in Neo4j: the heading-only section `#prerequisites` (3 tokens)
    had 5 RELATED edges at cosine 0.37-0.40 to unrelated pages; 6 of 20 DEPENDS ran from a section to its own
    parent, which CONTAINS already states; 83 % of RELATED were within one document, while the impact task never
    scores sections of the destination page; and 93 of 207 G4 candidates matched on "pod" (#observations).
    - G3: `window_pairs` no longer pairs a section with its own ancestor, nor a section under `depends.min_tokens`.
      Window distance is unchanged. Stats: `min_tokens`, `directed_pairs_skipped_nested_or_short`. G0's
      `g3_directed_llm_calls` is now an upper bound (G0 has no token counts). dev-pods-01: 510 -> 422 calls.
    - G2: sections under `related.min_tokens` get no RELATED edge and take no neighbour slot; every section is still
      embedded (G4 and the impact experiment read the vectors). Edges also carry `cross_rank_source` /
      `cross_rank_target` (rank among sections of other documents), and pairs within the cross top-k are kept, so
      the new rule `cross_top_k:k` can be chosen as `load_criterion`. It is not chosen yet: compare it with
      `top_k:5` on the impact dev split first. Edges written before this decision have no cross ranks and never pass
      `cross_top_k`. G5 and the upload experiment now pass the edge `attrs` straight to the rule.
      dev-pods-01 with the old e5 vectors: `top_k:5` 258 -> 245 edges, min cosine 0.82 -> 0.87; `cross_top_k:5` 275
      edges, all cross-document (`top_k:5`: 80).
    - G4: per user section the definers are ranked by term score x term IDF, IDF = ln((n_docs + 1) / documents whose
      sections define or use the term). Smoothed rather than a document-share cutoff: on 6 pages any share cutoff
      drops nearly every term, and in a two-page corpus every shared term is in every document yet is exactly the
      cross-document link. Candidates keep `term_idf`. Not yet measured on real def-use output.
    - `min_tokens` = 20 (the model-check cutoff, #39) in the run, data and dev configs; default 0, so the `exp_*`
      configs rebuild as recorded.
    Not done, and why: the review plan's judge check (bigger local model, temperature 0, 30+ gold `yes`) needs the
    model check code that #61 removed, so it waits for the researcher; prompt v2 (domain from `dataset.yaml`, no
    parent-child dependence) waits for that check; `related.thresholds` and `depends.term_match_min_cosine` still
    wait for a Qwen3 G2 histogram (#85, #87).
89. **G4 drops very common terms and short sections** (user, 2026-12-14, after reading `data-01` `candidates.jsonl`
    built with #88). IDF ranking alone left "Pod" / "Pods" (IDF 0.154, in all 6 pages) in about two thirds of the
    candidates: most sections have at most one specific term, so Pod filled the remaining slots of 5. The 3-token
    heading `_index.md#resource-sharing-and-communication` was also a "definer" of Pods in many pairs, since #88's
    `min_tokens` reached only G2 and G3. Meanwhile the ~40 candidates on specific terms (restartPolicy, Pending,
    terminationGracePeriodSeconds, livenessProbe, ...) gave 2 edges, so the judge is the other half of the problem
    (review plan step 1).
    - `depends.min_term_idf`: a term whose smoothed IDF (#88) is below it is never matched. 0.25 in the run, data
      and dev configs: it leaves out a term named by more than ~78 % of the pages (df > (n_docs + 1) / e^0.25), so it
      scales with the corpus; on 6 pages it drops Pod (0.15) and keeps deployment (0.56). A term in every page of a
      two- or three-page corpus (ln 3/2 = 0.41, ln 4/3 = 0.29) is still matched: there it is the cross-document link
      (0.3, first chosen, dropped it on three pages; review 2026-12-14). From four pages, a term in all of them goes. Stats: `index.min_term_idf` and the commonest terms
      left out, `index.terms_below_min_idf`.
    - Sections under `depends.min_tokens` get no def-use call, so they neither use nor define a term. Stats:
      `sections_skipped_short`.
    Default 0 / 0.0 keeps the `exp_*` configs as recorded. The upload experiment's local update (mode B) applies both
    G4 rules the same way, and stops if `related.min_tokens` or a `cross_top_k` load criterion is set, since its
    local RELATED rerank implements neither (#88).
90. **Judge check as an experiment script** (user, 2026-12-14, review plan step 3). With candidates cleaned up (#89),
    `data-01` still gets 2 cross-document DEPENDS from 53 candidates, judged by `Qwen3.8-Flash-Next`, a model never
    scored against the labels (the 0.25 / 0.17 of `model_check/report.md` is Qwen3.5-4B). `experiments/judge_check.py`
    replaces the model check removed by #61, outside `src/`: `run` calls the same `judge()` and prompt as G3 / G4 on
    every labelled row of `model_check/*sheet.csv` (the rows carry both texts, so no corpus is needed), repeats with
    seed, seed+1, ... (the seed is in the cache key, so a repeat is a fresh call), and reports precision, recall,
    unstable pairs, a 95 % Wilson interval of precision and pass = at least 10 judged yes, precision >= 0.6 and
    unstable <= 2 (the first Qwen3.8-Flash-Next run passed on 2/2 judged yes, interval 0.34-1.0, so the floor was
    added). `sheet` writes the next batch to label:
    batch 3 = 20 G3 window pairs + 20 cross-document REFERENCES pairs (sources that are "What's next" link lists left
    out) from `dev-concepts-01` G1, seed 17, groups only in `pairs.jsonl` (#40). Labels come from people only.
91. **Counterfactual prompt v2 to match the labelling question** (user, 2026-12-14). On 109 labelled pairs (13 yes,
    after batch 3) Qwen3.8-Flash-Next at temperature 0 found 3 of 13 yes (recall 0.23), 0 false yes, 3 unstable
    pairs. v1 asks whether A "cannot fully understand A or carry out what A says" without B and adds rules that
    push towards no; the sheets ask whether a reader of A alone "would miss a definition, fact, value or step that
    B explains". The labelled yes pairs are nearly all "A uses what B defines or specifies" (DNS subdomain name
    rules, emptyDir lifetime, the Pod termination sequence), which v1 lets the judge call understandable without B.
    `depends_counterfactual_v2.md` asks the sheet's question, says yes when A uses something B defines even if A
    reads roughly without it, and keeps "similar topic only" and "link for further reading" as no. Same
    placeholders and JSON as v1, so `judge()` is unchanged. `judge_check.py run --prompt` scores either version;
    G3 / G4 keep v1 until v2 is scored on the same pairs and wins on recall without a precision floor breach.
92. **Counterfactual prompt v3, between v1 and v2** (user, 2026-12-14). v2 on the same 109 pairs, temperature 0:
    recall 0.92 (12/13) but precision 0.48 (12/25, interval 0.30-0.67), 9 of the 13 false yes in the REFERENCES
    group. The judgements show one gap each way: v1's misses all read "A explains it sufficiently on its own, B is
    background / only linked"; v2's false yes read "A uses X and B is where X is defined", where the labellers'
    notes say A already states what it needs and B only adds more (plugin lists linking to each plugin's page,
    Deployment, Secret, lifecycle hooks). `depends_counterfactual_v3.md`: yes only when A relies on a specific
    detail, A does not state it, and B does; no when A states what it needs and B adds other detail, or when B is
    the topic's page without that detail; evidence_b must be the detail. Caution: v2 and v3 are written from these
    109 pairs, so their scores on them are optimistic; before G3 / G4 switch prompts, score the chosen version on
    a fresh labelled batch (`judge_check.py sheet`, batch 4).
93. **`depends.prompt` and batch 4** (user, 2026-12-14). v3 on the 109 pairs, temperature 0: 9 of 13 yes found
    (recall 0.69), 2 false yes (precision 0.82, interval 0.52-0.95), 1 unstable pair: the first variant to pass.
    The 2 false yes are PersistentVolume plugin lists linking to each plugin's page; the 4 misses read "A states
    what it relies on". G3 / G4 (and the upload experiment's local update) now load `depends.prompt` (default
    `depends_counterfactual_v1`, so recorded runs and the LLM cache keys stay as they were) and write its name to
    each edge's `prompt`. All configs keep v1: switch to v3 only when it also passes batch 4 = 40 new pairs from
    `dev-concepts-01` (20 G3 window, 20 cross-document REFERENCES, seed 19) that no prompt was written from.
94. **Judge DEPENDS by impact recall, not by gold agreement** (user, 2026-12-14). v3 on batch 4 (38 labelled pairs no
    prompt was written from): precision 0.40, recall 0.40 (2/5), 3 unstable pairs; all 147 pairs: precision 0.69
    [0.44, 0.86], recall 0.61, 4 unstable, so no prompt passes. The disagreements sit on "A names X, B is X's page",
    where the labels themselves differ (mc-132 no, mc-134 yes on near-mirror pairs), and the server answers
    differently across seeds at temperature 0. Rather than more prompt rounds, each needing a fresh labelled batch,
    the question decision 84 asks is answered directly: build DEPENDS on `exp-impact-01` with v3 and compare
    `+DEPENDS` with REFERENCES+RELATED and RRF on the dev split (paired recall@10, interval must exclude 0); test only
    when the researcher says so. `exp_impact.yaml`: llm.temperature 0, depends.min_tokens 20, min_term_idf 0.25,
    prompt v3 (G0-G2 inputs unchanged). Size on this corpus (4,158 sections, 3,831 with >= 20 tokens): G3 window 5
    = 24,436 calls; G4 = 3,831 def-use calls plus up to 5 judge calls per section; at the measured 1.44 s per
    judge call and ~5 s per def-use call, roughly 15-25 hours, resumable from the LLM cache. Known risk (impact plan
    section 2): the labels are sections that restate the same fact, not dependents, so DEPENDS may not help.

## Upload targets (2026-12-15)

95. **Upload suggests the document a file probably updates; it never sets it** (user, 2026-12-15). The path alone
    decides update or new (`store.detect`), so `distruptions.md` (a typo), `disruptions-v2.md` or
    `agent-101-20270103.md` each became a second current document with no SUPERSEDES. `depgraph_upload/match.py`
    compares the file with every current document on four signals: same file name once version / date / copy
    suffixes are cut, file names at least 0.85 alike (difflib), the same title (front matter or first level-1
    heading), and Jaccard >= 0.5 of the uncommon headings (in at most 2 % of documents, 3 or more each). Calibration
    on the 419 Kubernetes pages: names >= 0.9 alike join 2 pairs of different pages, >= 0.85 join 11, heading
    Jaccard >= 0.5 joins 4; each page matched against the others leaves 10 "likely" and 33 "possible". "likely" needs
    two signals or one specific one (the headings, a name or title no other document has, a name >= 0.9 alike).
    `add_file` stores the matches on the job file, the Upload panel shows them with a "Use as update" button, and
    the plan warns when a new path looks like a current document or an update keeps none of the current version's
    sections. Decision 78 stands: only the uploader's click sets `upload_as` and `dest_path`; nothing blocks a commit.

## QA fixes (2026-12)

96. **The upload scan catches more shapes and stops reading hashes as Thai IDs** (QA-019, owner 2026-12-15).
    `store.SENSITIVE_PATTERNS` adds `jwt`, `sk_api_key` (`sk-…`), `google_api_key` (`AIza…`) and
    `thai_mobile_number` (`0[689]x` or `+66`, dashes or spaces); `secret_assignment` now takes any value without
    spaces or quotes (passwords with symbols) and the Thai label `รหัสผ่าน`, but not a shell substitution
    (`TOKEN=$(…)`); `thai_national_id` allows spaces between the groups (as printed on the card) and ignores
    digits next to a hex letter, inside a uid (`abcd-` / `-abcd`) or a decimal number. Rescan of the 419
    Kubernetes pages, kind: before → after (files after): bearer_token 3 → 3 (2), email_address 22 → 22 (10), jwt
    0 → 3 (1), private_key 1 → 1 (1), secret_assignment 46 → 51 (18), thai_national_id 4 → 0; total 76 → 80. The
    new `jwt` and `secret_assignment` alarms are sample tokens and passwords printed in the Kubernetes docs: real
    shapes, so they stay (decision 97 gives the override). Only kind and count are reported, never the text.

97. **A person can override the scan for one file, with a reason; there is no global allow-list** (D2, owner
    2026-12-15). `JobFile.override` holds the flagged kinds, the reason and the time; `depgraph-upload override
    <job_id> <file_id> --reason "..."` and `POST /api/uploads/{job_id}/files/{file_id}/override` (under the same
    Host / Origin guard as the other upload routes) set it. Commit refuses a file while any flagged kind has no
    override; the refusal and the plan warning say how to override. An override moves a planned job back to draft
    (plan again), an empty reason is refused, a file the scan did not flag has nothing to override, and replacing
    the file's bytes clears it. The reason is copied into the new version record's `note`
    (`sensitive-data override (<kinds>, <time>): <reason>`) so it outlives the job folder. `VersionRecord.note` is
    new and left out of the JSON when empty, so existing versions files and G1 outputs keep their bytes (no stage
    version bump). The evidence test for QA-020 now uploads its Thai ID through a mistaken override, because the
    wider scan of decision 96 catches it.

98. **The Upload panel adds files one by one and keeps Upload off while a flagged file has no override**
    (QA-024, QA-025, owner 2026-12-15). `addFiles` catches each file's refusal (too large, not UTF-8, empty) and
    lists every refused file by name with its reason; the other files are still added. A file the scan flagged shows
    the kinds and a reason field with an Override button in its row (decision 97); Upload is disabled while any file
    has a flagged kind without an override, with the files and kinds shown under the button, and an error from the
    server is shown there too, not only at the top of the panel. `blockedKinds` in `web/src/api/uploads.ts` is the
    same rule as `JobFile.blocked_kinds` on the server. Checked in the browser pane against a scratch copy of the
    mini-commonmark fixture (5 files dropped: 3 refused and listed, 2 added; Upload off until the override, on after
    Check).

99. **No 13-digit ID literals in the tests** (D5, owner 2026-12-15). `tests/test_upload_store.py` built its Thai
    ID cases from literal numbers (lines 133, 134, 140). They are now made at run time from the checksum formula with
    a fixed seed (`fake_thai_id` of `tests/qa/test_pii_scanner.py`), and the two "not an ID" numbers are such IDs
    with the last digit changed. History is not rewritten: the old literals stay in earlier commits. A scan of
    `src/`, `tests/` and `web/src/` finds no checksum-valid 13-digit literal left.

100. **Jobs that will never commit lose their copies; abandoned plans lose their previews** (QA-011, first half
    of QA-020, owner 2026-12-15). `cancel` removes the job's `incoming/` and `preview/`. A commit refused for
    secrets or personal data now cancels the job and removes the same two folders, because the user was just told
    to remove that text; the message says to add the files again in a new job, or to override before commit
    (decision 97). This changes `test_a_file_with_secrets_or_personal_data_is_refused_at_commit` (the job is now
    `cancelled`, was `planned`) and the QA-020 evidence test, which now asserts that no copy of the value is left.
    After an upload job succeeds, every older job still `planned` goes back to `draft` with its preview removed:
    the finished job changed `docs/`, so that plan was out of date anyway (commit would refuse it on the docs hash);
    its `incoming/` stays so the user can plan again. A DEPENDS job does not do this (it leaves `docs/` as it is).
    `snapshot/` and `backup/` of `failed` jobs now count in the `upload.keep_snapshots` retention as finished ones
    do; a failed job beyond the newest N can then no longer be rolled back, as for finished ones.

101. **A purge removes one stored version of a document from every copy this repository keeps** (D1, QA-020,
    owner 2026-12-15, `docs/purge_design.md` approved with its four proposals). `depgraph-upload purge <doc_path>
    <version> --reason "..."` is a dry run that lists what would go (paths, bytes, LLM and embedding cache row
    counts, what cannot be reached; never the text); `--yes` runs a `purge` job under the lock: steps `purge`, `g1`,
    `g5`. The current version cannot be purged (upload the corrected page first). The purge removes the history
    file, the creator job's uploaded file and `preview/`, `snapshot/`, `backup/` of every upload job from the one
    that created the version to the one that replaced it; `cache/llm.sqlite` rows whose prompt holds a line (8+
    characters) of the version's sections that no staying text has (rows of unchanged sections stay); and
    `cache/embeddings.sqlite` rows whose key, recomputed with the current embedding config, is a section of the
    version that is not in the current corpus. Both cache files are vacuumed. The version record keeps its order,
    time, job and hash, gets `purged_at`, `purge_reason`, `purged_by_job`, and loses its title and section lists
    (a heading may hold the value). These fields are left out of the JSON when empty and are flat, so Version
    nodes keep Neo4j-safe properties. Rollback is refused for a purge job and, naming the purged version, for every
    job whose folders held it; later jobs still roll back. Not reached: copies outside the repository, other
    machines' caches, Neo4j backups, LLM server logs, embeddings of G4 terms and of other embedding configs. CLI
    only for now. Test: `tests/qa/test_purge.py` (no copy of the value is left under the test folder).

102. **The stop rule also runs over the whole step; `depgraph cache-clean` removes bad cached answers** (QA-015, D3,
    owner 2026-12-15). Caching is unchanged: unparsed answers are still stored under the same keys
    (`tests/test_llm_client.py` pins them). Each LLM step (G3 judgements, G4 def-use, G4 counterfactual) checks the
    rule at `stop_check_calls` as before and again at its end over all calls, when it had more calls than the first
    check (`shared/depends.whole_run_hit`); over the limit means exit 3, the stop record says `scope: whole_run`, and
    G3's stats add `stop_rule.all_calls`. In an upload / DEPENDS job exit 3 stops before G5, so no edges are loaded.
    `depgraph cache-clean [--prompt-version V] [--model M]` lists rows with no parsed answer or `done_reason`
    `length` (counts per prompt version, model and why; never the text); `--yes` deletes them, so the next run asks
    the LLM again. Changed tests: `test_def_use_goes_on_at_the_limit` (2 of 5 now stops at the end of the step) and
    `test_g3_stop_rule_exits_3` (message wording); the QA-015 evidence test now shows that a run with bad cached
    answers stops again until cache-clean. G3 and G4 have no stage version string, so there is nothing to bump; their
    edge files do not change for a run that passes.

103. **Each new LLM cache row records the server that answered; the key does not change** (D8, owner 2026-12-15).
    Decision 57 stands: `base_url` is not part of the cache key, so moving a server keeps the cache. `LLMClient`
    adds a nullable `base_url` column to `calls` with `ALTER TABLE` when a cache file lacks it (old rows stay NULL;
    `SCHEMA` itself is unchanged, so old and new files migrate the same way) and fills it for every new row with
    `server_of(base_url)`: scheme, host, port and path only, never a user, password or query string (organisation
    rule on secrets). The insert names its columns now.

104. **G3 / G4 replace their files only when the step ends; G5 refuses half a DEPENDS round** (QA-016, owner
    2026-12-15). G3 and G4 create `output/<run_id>/<stage>.running` before their first call and remove it when the
    step ends. A step that ends without a stop replaces its edge, judgement and unsure files (each written to a
    temporary name and moved in place by `write_jsonl`); a step stopped by the stop rule (exit 3) replaces nothing,
    so the previous files stay; a crash or an unreachable LLM leaves the marker and the previous files. G4 no longer
    deletes its files before the first call (only `--candidates-only`, which judges nothing, still removes them).
    G5 refuses with exit 3 and names the stage when a marker is left, or when a G3 / G4 edge points at a node this
    run no longer has (the results were made for other nodes); an upload's prune step removes exactly those edges,
    so upload rounds still load. A DEPENDS round's snapshot and rollback include the two markers. Changed tests:
    `test_an_early_stop_leaves_no_earlier_edges_for_g5` became `test_an_early_stop_keeps_the_previous_files`, and
    the two QA-016 evidence tests now show the file kept and G5 refusing.

105. **Section ids keep combining marks, so different Thai headings get different ids** (QA-012, owner
    2026-12-15). `markdown.slug()` now uses NFKC instead of NFKD and keeps letters, digits and combining marks
    (Unicode category M), as `heading_anchor` already did: `มี`, `มิ` and `ม` (and `ガス` / `カス`, Devanagari
    matras) no longer collapse into one slug told apart by `~2`, `~3` by position. An ASCII-only heading gives the
    same id as before (NFKC and NFKD agree on ASCII). Proof before the commit: `tests/test_golden_k8s.py` and
    `tests/qa/test_eval_labels.py` (909 gold ids resolve) pass unchanged, and a full ingest of
    `../kms-dataset/kubernetes` (commit `81b9dac`) into a scratch folder gives the same sorted list of 19,433
    `units.jsonl` unit ids before and after (none of its headings has a non-ASCII character). `INGEST_VERSION` is
    now `ingest-v3`, so corpus fingerprints change and the next G0 re-ingests. **Ids of pages whose headings hold
    Thai or other combining marks change once** (and accented Latin headings now keep the accent: `café`, was
    `cafe`): such pages must be re-ingested and their DEPENDS judged again. `C++` / `C#` still give `c`
    (punctuation, QA-017, not in this round).

106. **One whitespace rule for upload paths and file names: refused, never trimmed** (D7, owner 2026-12-15).
    `store._check_component` refuses every part of a destination path or file name that starts or ends with
    whitespace (any Unicode space, tab or no-break space), and the message names the part
    (`'a ' starts or ends with a space; remove it`). `normalize_dest_path` no longer strips the whole path. Before,
    `x.md ` and ` x.md` were trimmed silently as a destination, ` x.md` was kept as a file name, `a/ x.md` was kept
    and `a /x.md` refused (lead A5). Spaces inside a part are still allowed (`my page.md`). The Upload panel sends
    the path as typed. Changed tests: `test_good_dest_path` (it asserted the trimming) and the A5 table in
    `tests/qa/test_upload_names.py`.

107. **A rollback is written into the job before any file is touched** (QA-001, 2026-12-15). `rollback` sets
    `step: rollback` and saves `job.json` right after taking the lock. If the process dies part-way (a crash or
    Ctrl-C, which the `except Exception` path never saw), the next service's `recover()` finds the job (`step:
    rollback`, still `succeeded` or `needs_decision`, lock not held by a live process), marks it `failed` ("roll back
    again"), sets the knowledge base `stale` and releases the lock, so no new job can start on a `docs/` that no longer
    matches the run folder. A retry of such a job is refused; a second rollback finishes it (every restore step is
    idempotent). `ROLLBACK_STEP` moved to `jobs.py`. The QA-001 evidence test now shows the job flagged and the
    second rollback restoring the old knowledge base byte for byte.

108. **A rollback refused for the lock is written into the job, and the panel stops waiting** (QA-002,
    2026-12-15). When `rollback` cannot take the lock (another live process holds it, e.g. a CLI command), it writes
    `rollback not started (<time>): <reason>` into the job's `error` before raising, as `_execute` already did for a
    retry; the API worker still logs it. The job's status and files are unchanged. The Upload panel follows a
    background action by status and error now, so a new error ends the polling, and `ResultView` shows an error on
    a job that is not `failed`. The time in the message makes a second refusal read differently, so the panel sees
    it too. The QA-002 evidence test now asserts the message. The panel change is checked by typecheck and the web
    tests only, not in a browser.

109. **Job numbers come from a counter in `_kb/`, taken under the lock guard; jobs are ordered by it**
    (QA-005, QA-006, QA-007, 2026-12-15). `new_job_id` reads `_kb/job_seq` (or the highest number among the job
    folders, if higher, so a knowledge base made before this has no gap), creates the new job's folder and writes
    the counter, all under `_kb/LOCK.guard`, so a CLI and a viewer creating a job in the same second get two
    numbers. The id format is unchanged (`<UTC time>-<sequence>`, 4 digits or more: `JOB_ID` accepts 10000 and
    up), so every existing id still loads. `list_jobs` and the "a later job still stands" check of rollback order by
    the sequence number, never by the time part, so a clock moved back no longer lets an older job's rollback erase
    a newer version. The counter only counts up: a rollback does not restore it. Each call takes a number, so a
    number whose job was never saved is skipped. Changed tests: `test_job_ids_count_up_and_sort_by_time` (now
    `..._by_sequence`, expects 0003 after a reserved 0001), the QA-005 and QA-007 evidence tests, and
    `kb_picture` in the QA harness skips `job_seq` like the lock files.

110. **The lock records when its process started; a live pid with another start time is a dead holder**
    (QA-008, 2026-12-15). `LockInfo` gains `pid_started` (optional): the process creation time from
    `GetProcessTimes` on Windows, field 22 of `/proc/<pid>/stat` on Linux, `ps -o lstart=` elsewhere. `holder_alive`
    replaces the bare `pid_alive` check in `acquire_lock` and `interrupted_jobs`: the pid must be alive and, when the
    lock has a start time that can be read again, the times must match. So after a reboot that gave the dead job's
    pid to another program, the next service recovers the job (failed, retryable) instead of refusing every command
    until `_kb/LOCK` is deleted by hand. A lock without the field (written before this) or a start time that cannot be
    read falls back to the pid alone, as before. An older version reading a new lock sees an unknown field and treats
    the lock as half-written (held by nobody alive); do not run two versions on one knowledge base. The QA-008
    evidence test now shows the recovery; a new test covers the old lock format.

111. **Cancel and the start of a job decide under one guard** (QA-009, 2026-12-15). `cancel` reads, checks and
    saves `job.json` under `_kb/LOCK.guard` (now `jobs.kb_guard`), and `_execute`, after taking the lock, reads
    the job again and saves `running` under the same guard before the backup and the snapshot. Whichever comes first
    wins: a cancel that comes later is refused (`job ... is running`), and a worker that comes later finds
    `cancelled`, releases the lock and returns without touching anything. Before, a cancel during the snapshot
    succeeded and the worker then saved `running` over it. The guard is an OS file lock, so it also orders two
    threads of one process (the API worker and a request). Consequence: a crash during the backup or snapshot now
    leaves `running` on disk, so `recover()` marks the job failed (retryable) instead of leaving it `queued`; nothing
    outside the job folder has changed then, and a retry takes the snapshot again. Changed test:
    `test_crash_while_copying_the_snapshot_then_retry` (expected `queued`, now `failed`, then a retry).

112. **A hand edit in `docs/` is caught at plan, named, and the message gives the way out that works**
    (QA-010, 2026-12-15). Before, plan said "run `depgraph g0` and plan again"; doing that let the plan pass and
    G1's version check then failed on that and every later upload, and rollback did not help. Now:
    (1) when `docs/` differs from the run's corpus, plan names the files (up to five, then "and N more") and says:
    to drop an edit put the file back; to keep it run `depgraph g0`, then add the file to the job as an update of
    the same path (`existing_knowledge_update`), which records it as a new version. (2) After `g0`, plan compares
    each page in `docs/` with the `content_hash` of its current version record and refuses, naming the pages, when
    one differs and is not part of this job, with the same advice, so the job never reaches G1. A page added by hand
    (no version record) is not checked here. Deleting `state.json` by hand (the other half of lead A9) is unchanged.
    Changed tests: `test_a_hand_edit_is_caught_at_plan` (message) and the QA-010 evidence test in
    `tests/qa/test_upload_manual.py`, now the old advice refused at plan.

113. **Stage stats and impact summaries say which code, dataset, labels and config made them** (QA-023,
    2026-12-15). `stats_header` adds, after `measured`: `code_commit` (HEAD of this repository), `dataset_commit`
    (HEAD of the repository holding `dataset.root`), `labels_sha256` (the holdout links file, the labels of a stage
    run; None without one) and `config_sha256` (the config file's bytes). A commit ends in `+dirty` when a tracked
    file differs from it; a value that cannot be read is None, never guessed. The impact `summary.json` gets the same
    four fields; its `labels_sha256` is one sha256 over `index.jsonl` and the split's `expected.json` files (paths
    and hashes, so a document edit does not change it, a label edit does), and `config_sha256` is None for a run
    without `--config`. Paths are written relative to the repository (`output/exp-impact-01/corpus`,
    `../kms-dataset/...`): the summary's `corpus` and G0's `holdout.file`. The helpers live in
    `shared/common.py` next to `git_info`, so the tests' git stub covers them. Not changed (output files, or not
    named by the fix): the corpus `manifest.json` (`dataset.root` is absolute), `runs/<run_id>/config.json`, and the
    `summary.json` files already committed under `experiments/impact/results/`, which still hold an absolute path
    with the author's user name.

114. **False alarms are reported next to recall, at a cut-off chosen on dev** (D4, owner 2026-12-15: the design
    `docs/false_alarm_metric.md` approved as written). `experiments/impact/false_alarms.py` turns a ranking into
    flags with one of three rules: `score` (an `embed` cosine threshold; only `embed`'s scores mean the same in
    every event), `rank` (the top k, option A, for every other method: BM25 is unbounded, RRF is rank-based and the
    graph variants are min-max normalised per event) and `gate` (the top k with an `embed` cosine >= tau, option B,
    when the run has `embed`). `run_impact.py --target-recall R` (refused unless `--split dev`) chooses, per method
    and query, the strictest rule whose mean per-event recall over the scorable events is >= R (score: highest tau;
    rank: smallest k; gate: fewest sections flagged over all dev events on k in 10/20/50 and tau in steps of 0.01),
    writes `cutoffs.json` (with the provenance fields of decision 113) and adds `false_alarms` to `summary.json`:
    recall, precision and sections flagged on the scorable events; sections and documents flagged per event, a 95 %
    bootstrap interval and the share with none flagged on every event with no gold, split all / human_checked / by
    type; the same at R = 0.6 and 0.9 as sensitivity. A target that is never reached is reported as such, with the
    recall of flagging everything ranked. `--cutoffs <file>` applies frozen cut-offs and never chooses; it cannot be
    combined with `--target-recall`. Without either flag `summary.json` is as before; every existing field and
    `rows.jsonl` are unchanged (the harness ranks each event once, `harness.rank_cases`, and both the recall rows
    and the counts read it). `report.md` gets its own false-alarm table rather than two columns in the recall table,
    because a method has up to two rules. A BM25-only dev run (into a scratch folder) gives bm25/full top 50 and
    bm25/diff top 29, flagging 50 and 29 sections on each of the 37 no-gold events; `score` and `gate` were not run
    on real data, because loading the embedding model could write new query vectors to `cache/`.

115. **Every `/api/` route of a viewer bound to loopback answers only a loopback Host** (QA-021, 2026-12-15).
    `create_app` adds a middleware when `Settings.host` is a loopback name: a request to `/api/...` whose `Host` is
    not `127.0.0.1`, `localhost` or `::1` gets 403 (with the usual security headers), so a page whose DNS name was
    rebound to 127.0.0.1 can no longer read section text, search or the OpenAPI page. Before, only `/api/uploads`
    and `/api/kb` checked it (`cross_site_reason`, which also keeps its Origin / Sec-Fetch-Site checks for writes).
    The check lives in `depgraph_viz` because Vercel ships without `depgraph_upload`. A server bound to another
    address (`DEPGRAPH_VIZ_HOST=0.0.0.0`) is meant to be reached by other names and is not checked. `index.py`, the
    Vercel entry, creates the app with host `0.0.0.0`: Vercel never serves on loopback, and without this its default
    `127.0.0.1` would have turned the check on and refused every request. Checked by a test that loads `index.py`
    and gets 200 for `Host: kms-viewer.vercel.app` (it fails with the old `index.py`); not checked on a real Vercel
    deployment (that needs a push). The static frontend outside `/api/` is not checked (no graph data). Changed
    test: the viewer test client sends a loopback Host (`base_url`), as the upload tests already did.

116. **CI on every push and pull request** (QA housekeeping, 2026-12-15). `.github/workflows/ci.yml` runs two
    jobs on ubuntu-latest. Python 3.11 with uv: `uv sync --frozen --extra viz` (no `embed` extra: torch is GBs and no
    test needs it; `viz` brings uvicorn, which mypy needs for `depgraph_viz/__main__.py`), then `ruff check .`,
    `ruff format --check src tests experiments index.py`, `mypy` and `pytest -q -rs`. Web, Node 22: `npm ci`,
    `npm run typecheck`, `npm test`. The format check covers the code folders only: `ruff format --check .` fails on
    a Python snippet in `docs/references_design.md`, which is documentation. Expected skips on the runner:
    `tests/qa/test_eval_labels.py` (no `../kms-dataset` checkout); `tests/test_tokenizer_qwen.py` downloads the
    tokenizer (~11 MB) and skips only if Hugging Face is unreachable. Checked before the commit by replaying the
    Python steps in a fresh environment without extras (on Windows): 746 passed, 9 xfailed, nothing skipped there
    (the dataset sits beside the repository), ruff, format check and mypy clean. Not run on GitHub yet (needs a
    push), so the Linux-only code paths (`fcntl` lock guard, `/proc` start time of decision 110) first run there.

117. **Delete a document inside an upload job** (D6, 2026-12-15; design in `docs/delete_design.md`, approved by
    the owner with the reason required and broken links listed, not refused). An upload job carries
    `deletes: [{dest_path, reason, replaced_by}]` next to its files; a job may hold only deletes. Added with
    `depgraph-upload delete JOB PATH --reason TEXT [--replaced-by PATH]`, `POST/DELETE /api/uploads/{job}/deletes`
    (draft or planned jobs, same origin guard) or the panel's "Delete a page" form; the panel lists the entries
    in that section with a Keep button, not as rows of the file table as the design drew it (a smaller change).
    The plan leaves the paths out of the preview dataset and shows, per delete, the sections removed, the links of other pages that break (with the
    `replaced_by` hint in the warning), and the DEPENDS and RELATED edges with an end in it (counted from the run's
    files). It refuses: an empty reason, a path not in docs/ or without a current version, a path a file of the job
    also writes, the same path twice, and a `replaced_by` that is the page itself, another deleted page, or not in
    docs/ after the job. Commit copies the file to `backup/docs/` and `history/` (like a replaced file), removes it
    and its empty folders; the backup manifest lists it under `deleted`, so rollback puts it back. The last version
    record becomes `is_current: false` with its `history_path` and `deleted_at`, `deleted_by_job`, `delete_reason`,
    `replaced_by` (optional fields, left out when empty, so existing versions files keep their bytes; a validator
    refuses a current record that is deleted). G1 and G5 then build without the document, as they do for any page
    missing from docs/. A later upload to the same path is a new document whose version continues the numbering
    (the plan says so), and the SUPERSEDES edge links it to the deleted version. A purge of a deleted version counts
    the delete job among the jobs that hold it, so the delete cannot be rolled back after the purge. Tests:
    `tests/qa/test_delete.py` (commit, rollback, renumbering, purge, refusals, CLI) and an API test in
    `tests/test_upload_api.py`. Not done: no "undelete" other than rollback or uploading the page again; links in
    other pages are not rewritten.

118. **One set of link rules for every dataset; strict, no suffix guessing** (2026-12-15, owner: strict matching,
    every kind of source, dialect detection reported only). Before, a cross-document REFERENCES needed a
    `dataset.yaml` written for the source site: the 419 K8s pages read as plain CommonMark kept 353 REFERENCES and
    0 across documents (2,258 `/docs/...` links unresolved); `data/` needed `dialect: hugo` plus a `/docs/*`
    redirect file. `shared/ingest/links.py` now resolves links the same way in every dialect (`build_dialect`
    gives it each link the dialect itself leaves unresolved, so what a dialect resolved stays as it was):
    normalised paths (escapes, NFC, `\`, .md/.mdx/.markdown/.html/.htm, _index/index/README), a relative link read
    from the file's folder and, unless it names a `.md` file, from the page's pretty URL (two different pages =
    `ambiguous`), front matter `url`/`permalink`/`aliases`/`redirect_from`/`slug`/`id`, page ids (32-hex in a file
    name, as Notion exports; numeric or hex front matter ids on the dataset's own hosts, as Confluence), then a
    case-folded match; `[[Page#Heading|text]]` wikilinks by path, file name or title. The site's own hosts and its
    path prefixes are **learned from the corpus's links**: a distinct link votes for the shortest leading segments
    whose removal leaves an exact document path; a rule is kept with >= 3 votes and >= 20 % of the links that reach
    a page at all (links to pages a partial copy does not hold vote for nothing). `links.base_paths` /
    `links.site_hosts` in dataset.yaml pin them. Every step accepts one document; two or more stop at `ambiguous`.
    Measured on the 419 K8s pages against the Hugo resolver: suffix matching chose 17 wrong pages, the learned
    prefix none; with no dataset.yaml the corpus now has 2,317 REFERENCES (1,952 across documents) and every
    document pair the Hugo config finds, plus 10 links on `docs.k8s.io` (learned host) that it missed. With the
    Hugo config nothing that resolved changes target page; 4 links move from a page to the section their
    heading-text anchor names (`#the-eviction-api` when the heading sets `{#eviction-api}`): anchors also match the
    MkDocs slug (with its `_n` for repeats), the heading text, and HTML `id`/`name` in a section's blocks, again
    only when one section has the name. `unresolved_links.jsonl` gives `ambiguous` and `outside_root` besides
    `no_matching_file`; links to files that are not pages (`.png`, `.pdf`, ...) are skipped like external ones. The
    upload plan splits its unresolved warning by reason and warns when the learned rules change (only between corpora of the same `ingest_version`, so the first upload after an upgrade is not warned). A bare URL on a site host is the site root, never the page itself; `b/index.html` finds `b/_index.md`; HTML ids inside code examples are not anchors. G0 reports the
    learned rules and a `dialect_hint` when a commonmark dataset's pages use Hugo shortcodes; it never switches the
    dialect itself, because rendering renames sections (`heading-whatsnext` -> `whatsnext`). `ingest-v4`. Golden
    K8s corpus unchanged; tests: `tests/test_links.py` (one row per case, a docs site, an Obsidian vault, a Notion
    export, all without dataset.yaml). Not done: Jekyll `{% link %}` and MDX `<Link>` (a dialect each), mentions
    without a link (G4's job), glossary tooltips with no glossary pages.

119. **No block begins inside a Hugo comment or tag** (QA NEW-01, 2026-12-16). A section's text is rendered whole,
    its blocks one by one. Markdown can see a new block inside one Hugo construct: a list inside
    `{{< comment >}}...{{< /comment >}}`, or a tag split over two lines whose second line starts with `>}}` (read as a
    quote). Rendered in pieces, the tag stayed unmatched, so blocks and passages held hidden or broken text that the
    section did not, and G1's `sections_text_not_covered_by_passages` stopped the run. An upload had already
    written docs/ by then (the plan runs ingest only), which left the knowledge base `stale` until a rollback.
    `Dialect.unsplittable` now gives the ranges no block may begin inside (Hugo: comments, tags, escaped tags; none
    in CommonMark), and `parse_document` joins such a block to the one before it. A match that holds a second opener
    is an unclosed tag that ran into the next one; rendering drops the text between, so it is left out and G1 still
    stops there instead of losing text silently. `ingest-v5`. Measured on the 419 K8s pages: only
    `security-context.md`, `declarative-config.md` and `imperative-command.md` change (19,433 -> 19,424 units,
    21,332 -> 21,323 edges, all CONTAINS; REFERENCES unchanged), and G1 passes on all 419 (it refused these three).
    Golden K8s corpus unchanged. Tests: `tests/test_markdown.py`, `tests/qa/decisions/test_new_findings.py`. Not
    done: a heading inside a comment still starts a section and its hidden text stays; an HTML comment that begins
    mid-paragraph and runs past a blank line is still refused by G1; the plan still cannot foresee a G1 failure.

120. **High-risk uploads need a person's reason before commit; the uploader names the base version** (owner's
    answers Q2-Q4 in `docs/qa/upload_decisions/README.md`, 2026-12-16; changes "nothing blocks a commit" of decision
    95). The plan lists `reviews` (`depgraph_upload/review.py`, rule numbers of the matrix in `catalog.md`): R3 at
    least 30 % of the words go, R4 no section stays (`_intro` no longer counts as one, NEW-02) or
    the bytes or title are another page's, R5 the bytes of an
    older version, R6 edited from another version, R7 version / date / status goes back, R8 marked new but the page
    exists, R10 same bytes as another page, R11 / R12 looks like one / several pages, R15 two files of the job look
    alike, R17 a line differs only by a negation, R18 links of other pages break, change page or lose their section,
    R19 only front matter changes. Commit refuses (409, the job stays planned) without a reason: `commit JOB
    --confirm TEXT`, the API body `{reason, reviews}` or the panel. `reviews` names what the client showed, so a
    different list is refused. The reason and rules go into the version record's `note`. Every other warning stays a
    warning.
    Q4: `base_version` (CLI `add --base N`, the panel's "Edited from version") says what the file was edited from;
    while only version 1 exists nothing is asked, because no one's work can be lost. Metadata never decides what is
    newer; it only raises R7. Q3: loss is counted in words, not lines: 32 dev updates of K8s pages lose at most 15 %
    (52 % of lines), and of 353 pages cut to 60 % the rule finds 99 %. Partial files are not merged.
    Adding the new path and deleting the old one in the same job is a rename and raises neither R10 nor R11.
    `newly_broken_links` now also has links that still resolve but change target. The texts quote no body text and no
    metadata values except version, date and status, because job.json keeps them. Tests: `tests/test_upload_review.py`,
    `tests/qa/decisions/`. Not done: contradictions in other words (R14 and the rest of R17 need a classifier), the
    80-90 % truncations, and a second tab that changes only the destination of a file with nothing to confirm.

121. **`/api/dependents` says whether its list is complete; a PDF named .md is refused** (QA RT-03 and FM-02,
    2026-12-16). The answer has `complete` and `reason`. `complete` is false while an update runs, after a failed job,
    while any section waits for the DEPENDS round (a pending section may be one that depended on the node asked about,
    so it counts for every node), and when the run has no DEPENDS file. It is null for a run this server does not
    manage, because nothing is known about it. The state is read before the graph, so a round that ends in between
    gives a false "incomplete", never a false "complete". The viewer shows the reason and keeps the Dependents button
    usable while DEPENDS is pending. `check_content` refuses (415) a text that starts with `%PDF-` after a BOM or
    blanks; an all-ASCII PDF passed the NUL and UTF-8 checks. `/api/node` and `/api/neighbours` carry no such status.

122. **CI and the Vercel deployment removed for now** (user decision, 2026-12-16). Deleted `.github/workflows/ci.yml`,
    `vercel.json`, the root `index.py`, the three tests that read the Vercel files, and "Deploy on Vercel" in
    `viz/README.md`. Replaces 65, 67 and 116, and the Vercel parts of 66 and 115. FastAPI stays a base dependency,
    and the loopback Host check and the app's CSP are unchanged. Run the checks by hand:
    the commands are in `viz/README.md`, plus `uv run pytest` for the whole suite.
    Deleting the files does not disconnect a Vercel project from the repository: do that in Vercel (Project →
    Settings → Git). To bring either back, restore the files and tests from commit `0113249`.

123. **`config/data.yaml` uses DEPENDS prompt v3** (user decision, 2026-12-16; the other configs keep their prompt).
    Replaces, for this config only, the rule of 93 that v3 must pass batch 4 first; it did not (94: precision 0.40,
    recall 0.40, 2 of 5 yes). Reason: finding more of the dependencies matters more here than a few more wrong edges.
    One round of each prompt on 299 new Kubernetes pairs, 26 labelled yes (`docs/qa/depends_gold/`, Qwen3.8-Flash-Next,
    temperature 0.7), unweighted: v1 found 13 with 10 false yes (precision 0.57, recall 0.50), v3 found 18 with 13
    false yes (0.58, 0.69). The gain is in pairs linked across pages (10 against 5 found); within a page both found 8
    and v3 had 3 false yes against 1. This does not show that v3 is better: every 95% interval of v3 - v1 in the main
    analysis contains 0, and on the 245 pairs where all three reviewers agreed both found 6 of 9. The labels are
    provisional: Fleiss kappa is below 0.6 on three of the four forms (0.15, 0.63, 0.20, 0.43), and it is not confirmed
    that people gave every answer without AI. Edges already built keep the v1 answers until G3 and G4 run again; the
    prompt is part of the LLM cache key, so that round asks every pair again. To go back, set v1 and run G3 and G4.
    Confirmed by the user on 2026-12-16, after G3 to G5 ran again on `data-01` (job `20261216T095100Z-0016`): DEPENDS
    went from 18 to 68 edges, 54 of them new and 4 of the old ones gone. Three returned forms on the 54 call 25 right
    by majority (46%, 95% interval 34 to 59%; within a page 17 of 28, across pages 8 of 26; Fleiss kappa 0.50), so the
    wrong edges are more than "a few". These labels are not confirmed as human: the forms came back within 6.5 minutes
    of being made, for about 18,800 words. The 14 kept edges and the 4 lost ones were not reviewed.

124. **An upload checks the files of G0 and G1 before it goes on** (owner counts QA CR-08 as a defect, 2026-12-16). A
    stage could say exit 0 and leave cut, changed or old files; the job then succeeded with knowledge missing, because
    G5 compares only counts, and only with those files. G1 now writes `inputs` and `outputs_sha256` into its stats, and
    `wrong_g1_files` (`shared/ingest/corpus.py`) compares them, and the corpus manifest, with the files on disk. The
    upload job does this right after G1, so Neo4j still has the old graph when it fails. G1 uses the same check before
    it says "outputs already match inputs", so a retry builds damaged files again; stats from before this change have
    no hashes, so G1 runs once more for such a run (its node and edge files come out the same). Rejected: building the
    graph a second time and comparing it: slower, the upload package may not import a stage (62), and the same code
    would repeat the same mistake. Not covered: G2, G3 and G4 that say exit 0 with files missing (done in 125), a mistake
    in the logic of G0 or G1, and a corpus damaged after G0, for which a retry fails again and the job must be rolled
    back.

125. **The same check for G2, G3 and G4** (owner, 2026-12-16; QA CR-08). Their stats now hold `inputs_sha256`, taken
    before the stage reads, and `outputs_sha256`. After exit 0, and after G4's exit 4 before a person is asked (80), the
    upload job fails when a file differs from that record, or when the stage did not replace its stats file (it wrote
    nothing, and the old results would pass as new). It also compares the files of the earlier stages with their own
    records: a retry of G2 would otherwise read a cut `nodes.jsonl` and record that as right. Such a job fails again and
    must be rolled back. So Neo4j keeps the old graph, and the sections that wait for DEPENDS keep waiting. The
    fingerprint in `embeddings_ids.json` is of the texts and cannot see a damaged `embeddings.npy`, so the file's sha256
    is kept too and G2 embeds again when it differs. For a run made before this change, earlier stages without hashes
    are not compared. Not covered: a mistake in the logic of a stage, damage that happens while the stage writes and
    before it takes the hash, files changed between the last check and G5, and a stage run by hand from the CLI, where
    only G1 and the embeddings are checked.

126. **Lines are split where markdown-it splits them** (audit, 2026-12-17; `ingest-v6`). `str.splitlines` also splits at
    U+2028, form feed, U+0085 and others, so each one in a page moved the start of every later section up by a line:
    two of them (one, when no blank line comes before the heading) put text under the wrong heading, with no error.
    A page without them gives the same units. The version change makes G0's
    fingerprint new, so G1 builds once more; unchanged texts keep their cached answers and vectors.

127. **The secret scan reads prefixed names, JSON and code spans** (audit, 2026-12-17). `secret_assignment` needed the
    bare word: it found `password=` but not `DB_PASSWORD=`, `client_secret:`, `accessToken:`, `"password": "..."` or a
    value in backticks. On the local `kms-dataset` folder 178 of 4,023 pages are now flagged by it, 167 before
    (19 new, 8 gone: a YAML key such as `secret:` with only another key under it is no longer read as a value); on
    `data/docs` none, as before. A false alarm can be overridden with a reason (97).

128. **A purge also cleans the G3 / G4 judgement files** (audit, 2026-12-17; corrects 101). They hold quotes and reasons
    from the LLM, not only section ids. Every row about the document goes, from the run folder and every job snapshot:
    a row does not say which version it judged, G5 does not read these files, and the next DEPENDS round writes them
    again. DEPENDS jobs between the version's creator and its replacer lose their snapshot, like uploads, and cannot
    be rolled back (a later job already blocked that).

129. **A rollback keeps the marks of later purges** (audit, 2026-12-17). The job's backup of the versions file is older
    than the purge, so a rollback made the purged version look stored again. The marks are now written into the backup
    before it is restored, and G1 runs before G5, so the Version nodes show them too.

130. **`commit` takes the edit lock** (audit, 2026-12-17). It did not, so a cancel or an edit during its Neo4j check was
    overwritten; the job then failed on its removed files and blocked every upload. Not covered: the CLI and the
    server working on the same job at the same moment.

131. **G3 and G4 send `llm.concurrency` calls at once** (audit, 2026-12-17; default 4). One at a time, G3 on the 419 K8s
    pages is 30,624 calls at about 2 s each. The calls before the stop rule's first check still go one by one, and
    answers are handled in pair order, so the files come out in the same order. Seconds per call can rise, because the
    server works on several. Set 1 for a server that handles one request at a time. Measured 2026-12-17 (v3,
    effort medium, 64 fresh G3 pairs per level): wall 98.5 s at 1, 74.3 s at 4, 119.2 s at 8, 104.0 s at 16; the
    server's output stays at ~240-290 tokens/s, so 4 stays the default and more only raises latency per call.

132. **The phase-8 upload-mode experiment is removed** (owner, 2026-12-17; replaces the code part of #83). Steps 8.1-8.2
    were built (`experiments/upload_modes/`, `run_upload_modes.py`, `config/exp_upload_modes.yaml`, two test files,
    about 1,500 lines) but step 8.3, the run, never happened, while every change to G2 / G4 had to keep it working:
    it imported G2's private `_related_edge` and copied G2's tie-break. The code is in git history at `34c6463`
    (branch `upload-versions`); `docs/upload_experiment_plan.md` keeps the design. Bring it back from there if phase 8
    is picked up again.

133. **`llm.reasoning_effort` is sent with thinking off; live configs use `medium`** (owner, 2026-12-17). Every cached
    call so far carried reasoning although `thinking: false` (6-17 % of the output was the answer): this server ignores
    `enable_thinking`, as decision 20 found. `reasoning_effort` is now sent whenever it is set (`think_switch` in
    `shared/llm.py`); null leaves the request and the cache key as before, so recorded runs keep their answers.
    `check-llm` warns when reasoning comes back with thinking off. v3 on the 147 labelled pairs, temperature 0,
    2 repeats (`judge_check/flash-next-v3-b4*`):

    | effort  | s/call | out tokens | precision | recall | unstable |
    |---------|--------|------------|-----------|--------|----------|
    | (unset) | 1.60   | 488        | 0.69      | 0.61   | 4        |
    | none    | 0.64   | 103        | 1.00      | 0.33   | 0        |
    | low     | 1.28   | 359        | 1.00      | 0.39   | 4        |
    | medium  | 1.57   | 450        | 1.00      | 0.39   | 2        |

    The owner chose `medium` for `data.yaml` and `run.yaml`; the configs of recorded runs (`dev*`, `exp_impact`) stay
    null. `medium` is not faster than unset; every setting other than null trades recall for precision and re-asks
    every pair once (new cache keys).

134. **LEDGER edge-priority weights as presets; on dev the order of edge kinds changes nothing** (user, 2026-12-20).
    `impact.graph.LEDGER_PRESETS` holds the rows of LEDGER's Table 10 (Wang et al., Findings ACL 2026), target /
    REFERENCES / DEPENDS / RELATED: `default` 100/50/30/10 (= `LEDGER_WEIGHTS`), `scaled` 10/5/3/1, `boost_ref`
    100/80/30/10, `boost_dep` 100/50/45/10, `uniform` 25/25/25/25. `run_impact.py --ledger-weights` picks them;
    `default` keeps the name `<base>+ledger/n<n>`, so runs before the presets compare, others are
    `<base>+ledger:<preset>/n<n>`. Dev, diff query, 93 events, `exp-impact-01` (REFERENCES 2,283, RELATED 14,550,
    DEPENDS 0), `experiments/impact/results/2026-12-20-ledger-weights`, paired against rrf (bootstrap 2,000, seed 13):

    | method        | r@10  | r@50  | MRR   | paired r@10              | paired MRR                |
    |---------------|-------|-------|-------|--------------------------|---------------------------|
    | rrf           | 0.698 | 0.915 | 0.635 |                          |                           |
    | ledger n3, all four ordered presets | 0.657 | 0.871 | 0.588 | -0.042 (-0.106..+0.019) | -0.047 (-0.083..-0.013) |
    | ledger:uniform n3 | 0.660 | 0.871 | 0.591 | -0.039 (-0.097..+0.019) | -0.044 (-0.085..-0.005) |
    | ledger n10, all four ordered presets | 0.698 | 0.848 | 0.523 | +0.000 | -0.112 (-0.176..-0.051) |
    | ledger:uniform n10 | 0.697 | 0.858 | 0.551 | -0.002 (-0.025..+0.030) | -0.084 (-0.143..-0.026) |

    The four ordered presets give identical rankings here, and uniform is not worse but slightly closer to rrf: the
    opposite of the paper's Table 10. Why: targets (weight 100) fill the top n, so with n 10 recall@10 is rrf's own top
    10, and MRR falls only because a target that is also a neighbour of another target gains a kind weight and moves
    up inside the top 10; below the targets every 1-hop neighbour outranks every section with a better base score,
    which costs r@50. With no DEPENDS, `boost_dep` cannot differ from `default`. Rerun when `exp-impact-01` has G3 / G4.
    No setting was chosen; the test split was not run.

## Observations to carry forward

- G4 dev run (6 pods pages, Qwen3.5-4B), after the tie-break fix (#42): 207 candidates, 3 cross-document edges
  = 0.044 per section, below the post-G4 checkpoint (0.1); before the fix it was 2 edges (0.029). The researcher
  chose to note it and continue to G5. 93 of 207 candidates were matched on "pod"/"pods" and 30 on "container": every page in
  the pods subset defines or uses them. Pages that define kubelet, Deployment and Node lie outside the dev subset,
  so their true definers cannot be candidates here. Reported to the researcher; nothing was tuned.

- G3 first dev run (bug, fixed): page titles were filled from the Document node's `text`, which is the whole page,
  so every prompt held the page twice (~7,000 tokens) and 46 % of the first 100 calls were `yes` with a quote taken
  from the wrong copy. The stop rule fired as designed. The fix is in code only (prompt v1 unchanged); that run's
  cache is kept apart as `cache/llm_bug_whole_page_title_20261201.sqlite` and is not used.

- `concepts/extend-kubernetes/_index.md` and `concepts/extend-kubernetes/extend-cluster.md` share near-identical
  sections (25 pairs with cosine >= 0.99, several at 1.0). They are kept as they are in the dataset.

- Ollama 0.40.19 with `qwen3.5:4b-q4_K_M` returns reasoning in a separate `message.reasoning` field by default
  (thinking is on unless disabled). The way to switch it off is tested before G3 and recorded in the README.
- G3 at window 5 on all of `concepts/`: 4,785 pairs → 9,570 directed LLM calls (window 10: 15,358). Needed for the 72 h stop check.

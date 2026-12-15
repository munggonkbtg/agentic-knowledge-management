# Phase 1: system map and invariants (2026-12-15)

Read from the code at `65886ce` (branch `qa/2026-12-audit`). Every row names the function that does it. Where the
prompt's section 2 differs from the code, the code wins and the difference is marked **[differs]**.

## 1. Stages: what each reads and writes

`L` = `RunLayout(output/<run_id>)` (`core/layout.py`). Every stage also writes `L.stats(<stage>)` and appends to
`runs/<run_id>/` through `shared/common.record_stage` (G3-G5 also copy stats there).

| stage | reads | writes | skips when |
| --- | --- | --- | --- |
| G0 `g0_corpus.run_g0` | `<dataset>/docs/**` (every file, hashed), `<dataset>/dataset.yaml`, `<dataset>/_site/<files the spec names>` (`ingest/dataset.open_source`); holdout file (only counted); tokenizer files (unless `--no-env`); Neo4j + LLM reachability (unless `--no-env`) | `L.corpus/` = `documents.jsonl`, `units.jsonl`, `edges.jsonl`, `manifest.json` (`ingest/__init__.run_ingest`) | never (always rewrites the corpus) |
| G1 `g1_structural.run_g1` | `L.corpus/*` (via `manifest.outputs`), `dataset.holdout`, `dataset.versions` (`shared/versions.load_version_records`), tokenizer | `L.nodes`, `L.edges_structural`, `L.edges_out_of_scope`; if `passage.enabled`: `L.passages`, `L.edges_passage`; if versions file has rows: `L.versions`, `L.edges_version` (else removes them) | `_fingerprint` = G1_VERSION, run_id, scope, embedding model/revision/prefix/max_tokens, passage config, `corpus_inputs` (= corpus output hashes + holdout sha + versions sha) matches the stats file |
| G2 `g2_related.run_g2` | `L.nodes` (Sections), `cache/embeddings.sqlite`, model weights | `L.embeddings`, `L.embedding_ids`, `L.edges_related`, `L.related_sample` | **embedding only**: `_fingerprint` = G2_VERSION, model, revision, dtype, prefix, max_tokens, `(node_id, content_hash)` of every section. RELATED edges are recomputed every run |
| G3 `g3_depends_within.run_g3` | `L.nodes`, `prompts/<depends.prompt>.md`, `cache/llm.sqlite`, LLM server | `L.edges_depends_within`, `L.depends_within_judgements`, `L.depends_within_unsure` | per call: LLM cache key hit |
| G4 `g4_depends_cross.run_g4` | `L.nodes`, `L.embeddings` + `L.embedding_ids` (`load_section_embeddings`), `prompts/def_use_extract_v1.md`, `prompts/<depends.prompt>.md`, both caches, LLM server, model weights | `L.def_use`, `L.candidates`, `L.edges_depends_cross`, `L.depends_cross_judgements`, `L.depends_cross_unsure` (removed at start, lead C5) | per call: cache hit |
| G5 `g5_neo4j.run_g5` | `L.nodes`, `L.passages`, `L.versions` (if exists), every edge file from `edge_files()`, `related.load_criterion`, `.env` Neo4j keys | Neo4j: `MATCH (n:DGNode {run_id}) DETACH DELETE` in batches, then `CREATE` nodes/edges, read back, checks | never |
| `depgraph ingest` | as G0 | any `--out` folder | never |

Exit codes (`cli._run`, decision 60): 0 ok, 2 `DepgraphError`/`SetupError`, 3 checks failed / stop rule
(`StopRuleError`), 4 post-G4 checkpoint, 1 only for an uncaught bug.

### Upload package (`depgraph_upload`)

Folder `<dataset>/_kb/` (`store.KBPaths`): `LOCK`, `LOCK.guard` (OS lock around LOCK, `jobs._lock_guard`),
`state.json`, `versions.jsonl` (= `dataset.versions`), `jobs/<job_id>/{job.json, incoming/<file_id>.md,
preview/{dataset,corpus}, backup/{manifest.json, docs/<path>, kb/<name>}, snapshot/{run/, taken.json} or
snapshot/{files/, files.json}, logs/<stage>.log + <stage>.json + <stage>.<n>.log}`, `history/<doc path>/v0001__<UTC>__<sha8>.md`.

| step (`service.UploadService`) | reads | writes |
| --- | --- | --- |
| `create` | `state.json`, `jobs/` listing (sequence) | `job.json` |
| `add_file` | bytes, `L.corpus/units.jsonl` + documents (`match.Library.from_corpus`, per file) | `incoming/<file_id>.md`, `job.json` (with `sensitive` counts and `matches`) |
| `plan` (`plan.plan_upload`) | `docs/**`, `dataset.yaml`, `_site/`, incoming files, `L.corpus/` | `preview/dataset/` (full copy of docs + new files), `preview/corpus/` (full `run_ingest`), `job.plan` incl. `docs_sha256` |
| `commit` | `docs/**` sha256, Neo4j check | `job.json` (queued) |
| `_execute` -> snapshot | `L.root` | `backup/kb/state.json`, `backup/kb/versions.jsonl`, `snapshot/run/` (whole run folder, `runner.snapshot_output`) or `snapshot/files/` (DEPENDS) |
| `commit` step (`store.commit_files`, `versions.add_versions`) | incoming, `docs/` | `backup/docs/`, `backup/manifest.json`, `history/`, `docs/<dest>`, `versions.jsonl` |
| g0, g1, g2 / g3, g4 / g5 | subprocess `python -m depgraph.cli --config <cfg> <stage>`, env `DEPGRAPH_UPLOAD_JOB=<job_id>`, cwd = parent of the config's folder | stage outputs, `logs/` |
| `prune` (`diff.node_diff`, `diff.prune_depends`) | `snapshot/run/nodes.jsonl`, `L.nodes` | `L.edges_depends_within`, `L.edges_depends_cross` rewritten; `state.pending_sections` |
| `finish` | stats | `state.json`, `job.json`; `_cleanup` removes `preview/` and `snapshot/` + `backup/` of finished jobs beyond `keep_snapshots` |
| `rollback` | backup, snapshot | `docs/`, `history/`, `versions.jsonl`, `L.root` (`rmtree` + `copytree`), `state.json`; reruns g5 if `reached_g5` |
| `recover` (constructor) | `jobs/*/job.json`, `LOCK` | jobs left `running` by a dead pid -> `failed`, state `stale`; undoes a half commit |

API (`depgraph_upload/api.py`, attached by `depgraph_viz.app` only when `DEPGRAPH_VIZ_UPLOAD_CONFIG` is set, host
is in `LOOPBACK = (127.0.0.1, localhost, ::1)` and `upload.enabled`): `GET /api/kb/tree`, `GET /api/kb/versions`,
`POST /api/kb/depends`, `POST/GET /api/uploads`, `GET /api/uploads/{job_id}`, `PUT/PATCH/DELETE
/api/uploads/{job_id}/files/{file_id}`, `POST /api/uploads/{job_id}/{plan,commit,cancel,retry,rollback,decision}`.
Every upload route passes `cross_site_reason` (Host must be a loopback name; `Sec-Fetch-Site != cross-site`;
non-GET `Origin` netloc must equal Host). Long work (commit run, retry, rollback, decision, depends) runs on one
`Worker` thread.

Viewer (`depgraph_viz/api.py`, read-only Cypher in `queries.py`): `GET /api/health, /capabilities, /runs,
/schema, /graph, /search, /node, /neighbours, /dependents`. `/node` returns `properties(n)`, i.e. the full text of a
Section or Passage; `/graph`, `/neighbours` return a `preview_chars` preview; `/search` matches on text. Static files from `web/dist`. No authentication in the app; on Vercel
the README asks for Deployment Protection (lead E3).

### Experiments (`experiments/`, not installed; read `kms-dataset/kubernetes/eval/`)

`run_impact.py` / `impact/harness.py` read `<dataset>/eval/incoming_documents/{index.jsonl, <folder>/expected.json,
incoming file}`, `splits` via `index.jsonl.split`, a run's `output/<run_id>/` (nodes, edges, embeddings) and write
`experiments/impact/results/<date>/`. `upload_modes/` copies `kubernetes/` into `experiments/upload_modes/work/`,
drives `UploadService` directly and writes its own run ids. `judge_check.py` reads `model_check/*sheet.csv` and
calls the real `judge()`. `mentions.py` reads a run plus `--masks link_masks.jsonl`.

## 2. Id formats

| id | format | built by | parsed / compared at |
| --- | --- | --- | --- |
| doc id | `id_prefix + <posix path under docs/>` (K8s: `content/en/docs/...`; `data/`: no prefix) | `ingest/dataset.Source.doc_id` | `doc_id.removeprefix(id_prefix)` in `shared/versions.validate_versions:109`, `depgraph_upload/versions.init_records:51`, `ingest/corpus.py:56`; `service.tree` / `versions_of` (`id_prefix + path`); experiments `--id-prefix` / `--kb-prefix` defaults `content/en/docs/` and `kubernetes/docs/` |
| section id | `<doc_id>#<slug(h1)>/<slug(h2)>...`; level-0 preamble `<doc_id>#_intro`; duplicates of a slug path get `~2`, `~3` by position | `ingest/markdown.parse_document:420`, `slug()` = NFKD, lower, drop `[^\w\s-]`, `[\s_]+` -> `-`, fallback `x` | `g1_structural.INTRO_SUFFIX`; `experiments/mentions.py:121` (`endswith("#_intro")`), `mentions.py:161` (`split("#")[0]` = doc id), `mentions.py:217`, `judge_check.py:173` (`rsplit("#",1)`); diff by equality (`diff.node_diff`, plan) |
| block unit id | `<section_id>#<p|l|c|t><k>` (paragraph, list, code, table; k from 1 within the section) | `markdown.parse_document:471`, `TYPE_LETTER` | `impact/audit_events.section_of` (walks `parent_id`, not the string); gold labels in `expected.json` |
| anchor | GitHub style, keeps combining marks; duplicates `-1`, `-2` | `markdown.heading_anchor` | link resolution `markdown.py:282` (`href.partition("#")`) |
| passage id | `<section_id>#psg<k>` | `passages.py:283` | `schemas.Passage._check` (`f"{parent_id}#psg{order}"`) |
| version id | `<doc_id>@v<4 digits>` | `schemas.version_id` | no parser found (G1 builds, G5 loads, viewer title) |
| graph edge id | `sha256("<type>|<source>|<target>")` (64 hex) | `schemas.edge_id` | equality; RQ3 compares edge-id sets |
| corpus edge id | `sha256("<source>\x1f<target>\x1f<type>")[:32]` (kms-dataset `graph.edge_id`) | `markdown.corpus_edge_id` | masks: `link_masks.jsonl` `edge_id`; G1 drops masked edges by it; `REFERENCES.attrs.dataset_edge_ids` |
| pair id | `"<source>=><target>"` | g3:94, g4:219/279, `upload_modes/local_update.py:360` | key for `write_jsonl(..., "pair_id")` |
| job id | `<UTC %Y%m%dT%H%M%SZ>-<4-digit seq>`, seq = max existing + 1 | `jobs.new_job_id` | `jobs.JOB_ID = ^\d{8}T\d{6}Z-\d{4}$` (load, list, sequence); ordering by string in `list_jobs` and `service.check_rollback` (`j.job_id > job_id`) |
| file id | `f<3 digits>` (+ `x` until unique) or client-chosen, `str.isalnum()` <= 40 chars | `service.add_file` | `JobPaths.incoming_file` -> `incoming/<file_id>.md` |
| history name | `<dest_path>/v<4 digits>__<UTC digits+T+Z>__<sha8>.md` | `store.history_name` | stored as `history_path` in versions file |
| LLM cache key | `sha256(json.dumps(request, sort_keys))` of model, revision, `prompt_version`, think, temperature/top_p/top_k/max_tokens/seed, messages, `api: "openai"`. **No base_url, no API key** | `llm.LLMClient.call` | table `calls` in `cache/llm.sqlite` |
| prompt version | `<name>@<sha256(file)[:12]>` | `llm.load_prompt` | inside the LLM cache key |
| embedding cache key | `sha256(json([model, revision, dtype, prefix, max_tokens, text]))` | `embedding.cache_key` | table `vectors` in `cache/embeddings.sqlite` |
| corpus fingerprint | manifest `inputs` (sha256 per docs file), `outputs` (sha256 per corpus file), `fingerprint` over ingest version, spec sha, inputs, site files | `ingest/__init__.py:132-139` | G1 `corpus_inputs`; upload `init_records` compares `docs_sha256` with `inputs` |
| G1 / G2 fingerprints | see table in section 1 | `g1._fingerprint` (`repr(sorted(...))`), `g2._fingerprint` (`json.dumps`) | stats file of the stage |

## 3. Environment variables

| variable | read by | notes |
| --- | --- | --- |
| `DEPGRAPH_CONFIG` | `core/config.load_config` | config path when `--config` is absent |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY_HEADER` | `config.apply_llm_env` (repo `.env` first, then shell) | names recorded in `env_overrides`, values not |
| `LLM_API_KEY` | `config.llm_api_key` | never in `Config`; sent as a header |
| `EMBEDDING_DEVICE`, `EMBEDDING_DTYPE`, `EMBEDDING_BATCH_SIZE` | `apply_llm_env(..., EMBEDDING_ENV_KEYS)` | **dtype is in the G2 fingerprint and embedding cache key; device is in neither** (lead C7) |
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | `shared/neo4j_store.load_credentials` (`.env` first, then `os.environ`) | `https://` URI switches to the HTTP Query API (`neo4j_http.py`) |
| `DEPGRAPH_UPLOAD_JOB` | set by `runner.subprocess_runner`; read by `depgraph.cli._warn_if_upload_running` | only silences a warning; the CLI never refuses to run while `LOCK` exists (lead A9) |
| `DEPGRAPH_VIZ_HOST, PORT, ENV_FILE, DATABASE, STATIC_DIR, OVERVIEW_LIMIT, MAX_NODES, MAX_EDGES, PREVIEW_CHARS, UPLOAD_CONFIG` | `depgraph_viz/settings.Settings.from_env` | |
| `PYTHONIOENCODING` | set to `utf-8` for stage subprocesses | needed on the cp874 console |
| `SSL_CERT_FILE` | `ssl.create_default_context()` in `neo4j_http` | Zscaler machines |

## 4. Where one repository (or machine) assumes something about the other

1. **Id algorithm vs gold labels.** `expected.json` labels are unit ids made by kms-dataset v0.2's parser; they
   resolve only while `slug`, `heading_anchor`, `TYPE_LETTER`, the block splitter, the Hugo renderer and
   `dataset.yaml: id_prefix` stay byte-compatible. `test_golden_k8s.py` pins 13 pages; nothing pins the 445 events
   (lead F1).
2. **Two path spellings.** `index.jsonl` / `expected.json` use `kubernetes/docs/...` (`document_path_in_kb`),
   ids use `content/en/docs/...`; the mapping lives in CLI defaults `--kb-prefix` / `--id-prefix` and the
   constant `upload_modes/experiment.KB_PREFIX`, not in `dataset.yaml`.
3. **Masks.** `dataset.holdout` points at `kubernetes/eval/rq1/link_masks.jsonl`, keyed by the 32-hex corpus edge
   id; `markdown.corpus_edge_id` must stay equal to kms-dataset's `graph.edge_id`. G1 reads `eval/` through this
   one file (by design; it is the RQ1 hold-out), so "the builder never reads eval/" is true for G0 only.
4. **Which dataset state.** `dataset.root: ../kms-dataset/kubernetes` is whatever is checked out; the corpus
   manifest records file hashes and `dataset.root`, `record_stage` records this repo's git info (lead F2).
5. **Read-only by config only.** Upload is off unless `upload.enabled` (only `config/data.yaml`), which is what
   keeps `kms-dataset` from being written; G0/G1 themselves write only under `paths.output`.
6. **Leftover `kms-dataset/data/`** (git-ignored, 129 files: v0.2 `processed/k8s/*`, `clark/`) sits beside the
   current layout. Nothing in this repo reads it; it is outside `MANIFEST.json` and the hashes above.
7. **Machines.** Development on Windows, runs on macOS: path case (`store.path_key` casefolds, `commonmark.path_index`
   lowercases and keeps the first), NFC (`dest_path` NFC, `docs_sha256` keys raw from the file system), `os.replace`
   semantics (`files.replace_file` retries on Windows), pid lock (`jobs.pid_alive` Windows/Unix branches),
   embedding device/dtype/BLAS (floats differ, the cache key sees only dtype).
8. **LLM cache shared across servers.** No `base_url` in the key (decision 57, on purpose): two servers serving
   different builds under one model name share entries (lead C2).

## 5. Invariants the later phases attack

Knowledge base (upload):

- **I1** When `state.kb_state == in_sync`: `docs_sha256(docs)` == sha256 of current rows in `versions.jsonl` (per doc,
  in scope) == `L.corpus/manifest.json.inputs`, and G1's `nodes.jsonl` was built from that corpus.
- **I2** Every document in scope has exactly one current version; orders are 1..n without gaps; `SUPERSEDES` is one
  chain per document; every `history_path` of a non-current version exists under `history/` and its sha256 equals
  that version's `content_hash`.
- **I3** `LOCK` exists iff exactly one job is `running` (or a rollback is in progress) and its pid is alive.
- **I4** `kb_state == updating` only while a job runs; `stale` iff some job is `failed` or `needs_decision` and is
  `last_job`.
- **I5** No dead end: from every reachable (job status, kb_state) some command leads back to `in_sync` or
  `depends_pending` without editing files by hand.
- **I6** Rollback of the latest job restores `docs/`, `history/`, `versions.jsonl`, `state.json` and `output/<run_id>/`
  byte for byte to their state before the job, and Neo4j to the snapshot's graph.
- **I7** A crash (any exception, including `KeyboardInterrupt`) at any point, followed by a new `UploadService`, leaves
  either the pre-job or the post-job state, never a mix, and `retry` / `rollback` complete.
- **I8** No file flagged by `check_content` ever reaches `docs/`, the corpus, the LLM, Neo4j or the viewer; copies of
  its bytes outside `incoming/` are removed by cancel / refusal / rollback.
- **I9** Job ids are unique and their string order is creation order.

Graph:

- **I10** Every edge endpoint in every edge file exists as a node (nodes, passages, versions) of the same run.
- **I11** Unit ids are unique; every `parent_id` exists; `CONTAINS` is a tree; section texts cover the document body.
- **I12** After G5: Neo4j node/edge counts per type == files; no node of another `run_id` touched; no duplicate edge.
- **I13** A rerun with unchanged inputs is byte-identical (G0, G1, G2 edges, G3/G4 from cache), independent of file
  system listing order.
- **I14** Any change to an input that changes an output changes the stage's fingerprint (G1, G2) or the cache key
  (LLM, embedding).
- **I15** No masked link (RQ1) appears in any text the model or Neo4j sees.
- **I16** No DEPENDS edge whose endpoint was added, changed or removed since the last DEPENDS round is in Neo4j while
  `kb_state == depends_pending`.

Evaluation:

- **I17** Every gold label id in `expected.json` resolves to a unit of the T0 corpus (or the drop is counted and
  reported); the count is pinned.
- **I18** Graph building never opens a file under `eval/` except `dataset.holdout`; no experiment reads `test` ids
  while choosing settings.
- **I19** Metric functions equal hand-computed values on fixed cases.
- **I20** `kms-dataset/` is byte-identical before and after every run.

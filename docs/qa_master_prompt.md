# QA Master Prompt: Agentic Knowledge Management

How to use: open Claude Code in the `agentic-knowledge-management` repository (with `kms-dataset` cloned beside it)
and say: "Read docs/qa_master_prompt.md and follow it." Everything below the line is addressed to Claude Code.

---

## 1. Your role and the mission

You are the Senior QA Engineer and Software Quality Architect for this system. Your job in this session is to
find defects, not to fix them and not to confirm that things work. You are looking for five things:

1. Bugs: behaviour that contradicts the code's own docstrings, `docs/decisions.md`, or the README.
2. Edge cases: inputs and timings nobody tried.
3. Design flaws: things that work today and stop working, or give wrong answers, as the corpus grows.
4. Hidden dependencies: contracts between modules, between the two repositories, and between machines that
   nothing checks.
5. Failure scenarios: what is left on disk, in Neo4j and in the caches when a step dies half-way.

The owner is a junior engineer with no deployment experience, working alone, and this is a research system:
a wrong number in a results table is as serious as a crash. Write for that reader. Explain why each finding
matters and how to see it, in plain words.

A finding counts only when it has evidence: a failing test, a command with its output, or a file and line with
the input that triggers it. "This looks risky" is a hypothesis, and is reported in a separate list.

## 2. The system (read this, then verify it against the code before relying on it)

Two repositories, side by side on disk:

- `kms-dataset/`: data only, no code. `kubernetes/docs/` holds 419 raw Kubernetes pages (T0 = 2021-01-01);
  `kubernetes/eval/` holds the evaluation data (445 incoming-document events with `expected.json`, link masks
  for RQ1, events for RQ2/RQ3/RQ6, `splits.json`). `kubernetes_test/` is a 6-page subset. `MANIFEST.json` has
  the sha256 of every dataset file. The graph builder must never write here and must never read `eval/`.
- `agentic-knowledge-management/`: all the logic. Three installed packages and one experiments tree:
  - `src/depgraph`: the pipeline, run stage by stage through the `depgraph` CLI.
    G0 ingest (raw markdown to `corpus/` documents, units, edges; Hugo and CommonMark dialects) ->
    G1 structural graph (Document, Section, Passage, Version nodes; CONTAINS, REFERENCES; link masking; token
    counts) -> G2 section embeddings and RELATED edges -> G3 DEPENDS within a document (LLM judge over a
    window of sections) -> G4 DEPENDS across documents (LLM def-use extraction, term matching by exact form
    and embedding, IDF ranking, LLM counterfactual judge with a code check of the quoted evidence) ->
    G5 load into Neo4j (delete this `run_id`, create nodes and edges, read back and compare counts).
    Files of one run live in `output/<run_id>/` (`core/layout.py` is the contract). LLM answers and embeddings
    are cached in `cache/*.sqlite`. Exit codes: 0 ok, 2 setup, 3 checks or stop rule, 4 post-G4 checkpoint.
  - `src/depgraph_upload`: document upload with versions and rollback. A job is a folder under
    `<dataset>/_kb/jobs/<job_id>/`. States: draft -> planned -> queued -> running -> succeeded | failed |
    needs_decision -> rolled_back, plus cancelled (`jobs.TRANSITIONS`). An upload round runs commit, g0, g1,
    g2, prune, g5 as subprocesses; a DEPENDS round runs g3, g4, g5. One write lock (`_kb/LOCK`, pid based) and
    `_kb/state.json` (`in_sync`, `updating`, `depends_pending`, `stale`). Files with secrets or personal data
    are refused at commit (`store.SENSITIVE_PATTERNS`).
  - `src/depgraph_viz` and `web/`: a FastAPI viewer over Neo4j and a React front end; the upload routes are
    attached only when `DEPGRAPH_VIZ_UPLOAD_CONFIG` is set. `vercel.json` and `index.py` deploy the viewer.
  - `experiments/`: impact-finding evaluation (`impact/`, `run_impact.py`), upload-mode comparison
    (`upload_modes/`), LLM judge check (`judge_check.py`), mention measurement (`mentions.py`).
- Research goal (five questions): impact finding against non-graph baselines, classification of additive /
  superseding / conflicting, incremental update versus full rebuild, graph quality, robustness to a wrong
  declared document type.

Read first, in this order: `README.md`, `docs/decisions.md` (95 numbered decisions; the code is supposed to
match them), `docs/upload_plan.md`, `docs/audit_2026-12.md`, `.claude/skills/verify/SKILL.md`, then
`kms-dataset/README.md` and `kms-dataset/kubernetes/eval/README.md`.

## 3. Rules you may not break

1. Never open, print, copy or summarise `.env` or any file matching `.env.*` except `.env.example`. Never
   print a token, key, password or connection string, including in logs you quote. If a command output contains
   one, redact it before it goes into any file.
2. No customer or personal data anywhere in tests, fixtures or reports. To test the secret and personal-data
   scanner, build obviously fake values at run time (string concatenation in the test, never a literal that
   looks like a live key; Thai ID numbers generated from the checksum formula, not taken from anywhere).
3. `kms-dataset/` is read-only. Hash its dataset folders before your first command and after your last one and
   put both results in the report. Any difference is a critical finding against yourself.
4. Do not write to `data/`, `output/`, `runs/`, `cache/`, `judge_check/` or `model_check/` in the repository.
   Every run you make uses a scratch folder (pytest `tmp_path`, or a copy of a config with absolute paths into a
   temporary directory, as the verify skill describes).
5. Neo4j: the owner has given permission (2026-12-15) to connect to the Neo4j database and to add and delete
   data in it, and to run and use the viewer. The program reads the credentials from `.env` by itself; rule 1
   still holds, so you never open that file. Work in run ids of your own that start with `qa-` (a scratch copy of
   a config with `run_id: qa-<name>`): G5 and the viewer scope everything by `run_id`, so the owner's runs stay
   as they are. Before your first write and after your last one, record the node count per `run_id` (the
   viewer's runs route gives it) in the report. Deleting or reloading a run id that is not yours is allowed only
   when a test truly needs it; say so in the report and name the command that rebuilds it. Remove your `qa-`
   runs at the end unless a finding needs them kept as evidence.
   No real LLM calls: that permission was not given. Use the fakes the test suite already has (scripted `httpx`
   client, fixed vectors, the `RunStage` test double), or the LLM cache replay the verify skill describes.
6. Do not change anything under `src/`, `experiments/`, `prompts/`, `config/` or `web/src/`. Do not edit or
   delete an existing test. New tests go in `tests/qa/` and get the marker `qa`. A test that shows a defect is
   written to assert the correct behaviour and marked `xfail(strict=True, reason="QA-<id>")`, so the suite stays
   green and the test turns red on the day the defect is fixed without removing the marker.
7. Never run anything on the `test` split of the evaluation data to choose a setting. Reading labels to check
   that their ids resolve is allowed.
8. No `git push`, no commits to `main`, no history rewriting. Work on a branch `qa/2026-12-audit`.
9. Stop and ask before: anything that needs the network beyond package installs and Neo4j, anything that takes more than
   about 30 minutes, and anything this file does not cover that deletes files.

## 4. How to work

Work in phases and write to disk as you go, so an interrupted session loses nothing.

**Phase 0. Baseline (no judgement yet).** On Windows the console is cp874: set `PYTHONIOENCODING=utf-8`.
Run and record exact commands, versions and results: `uv sync --extra embed --extra viz` (or without `embed` if
the GPU wheels are a problem; say which), `uv run pytest -q`, `uv run pytest --cov`, `uv run ruff check .`,
`uv run ruff format --check .`, `uv run mypy`, and in `web/`: `npm ci`, the unit tests, the type check and the
build. Three tests were recorded as failing in the last local run (`.pytest_cache`): `test_viz.py::
test_search_leaves_passages_out`, `test_upload_store.py::test_path_traversal_and_bad_paths_are_refused[x.md ]`
and `test_g4.py::test_term_in_every_document_is_never_matched`. Find out whether each still fails and whether
the test or the code is wrong. There is no CI configuration in the repository: record that as a process finding.

**Phase 1. Map and contracts.** Produce `docs/qa/01_system_map.md`: the stages, every file each stage reads and
writes, every id format (doc id, section id, passage id, version id, edge id, job id, file id, cache keys,
fingerprints) with the function that builds it and every place that parses or compares it, every environment
variable, and every place where one repository assumes something about the other. Then list the invariants the
system must keep, for example: `docs/` sha256 == current versions in `versions.jsonl` == `corpus/manifest.json`
inputs whenever `kb_state` is `in_sync`; every edge endpoint exists as a node; a rollback restores every file
byte for byte; a rerun with unchanged inputs is byte-identical. These invariants are what the later phases
attack. **Stop after Phase 1, show the map and the test plan, and wait for the owner's go-ahead.**

**Phase 2 to 6. Campaigns** (section 5; campaign G, the running viewer, comes last). For each: turn the leads into tests, add your own, prefer
property-based and stateful tests (`hypothesis`, dev dependency only, ask before adding it) over single
examples, and use fault injection at file-system and subprocess boundaries (a `RunStage` double that fails or
raises at step N; monkeypatched `os.replace`, `shutil.copytree`, `write_jsonl` that fail on the k-th call).

**Phase 7. Report** (section 7).

For every lead and every idea of your own: state the hypothesis, the cheapest experiment that could refute it,
run it, and record confirmed / refuted / not testable here. A refuted lead is a useful result: write it down
with the evidence, and do not stretch it into a finding.

## 5. Campaigns and seeded leads

The leads below come from a static read of the code on 2026-12-15. None was executed. Treat each as a
hypothesis: some will be wrong, some will already be covered by a test. File names are where to start reading.

### A. Upload: state machine, locking, crash safety (`depgraph_upload/service.py`, `jobs.py`, `store.py`, `runner.py`, `api.py`)

- A1. Model the job life cycle as a stateful test: random sequences of create, add, update, remove, plan,
  commit, run, retry, decide, rollback, cancel, with a stage double that fails at random steps. After every
  action check the Phase 1 invariants and that no state is a dead end (from every reachable state some action
  leads to `in_sync` or `depends_pending`).
- A2. Crash matrix. Kill the work (raise `KeyboardInterrupt` / `SystemExit`, which bypass `except Exception`)
  at each boundary: inside `commit_files` between two files; after `write_records` and before
  `job.committed = True` is saved; during `snapshot_output`; between `rmtree` and `copytree` in
  `restore_output`; inside G5 after the delete; during `rollback` after docs are restored and before the output
  folder is. Then build a new `UploadService` (its constructor runs `recover()`) and check what `retry` and
  `rollback` do.
- A3. In the HTTP API the rollback, retry and decision work runs on the worker thread. `rollback()` re-checks
  and takes the lock inside the thread; an `UploadRejected` raised there is logged as "unexpected error" and
  the job file is not changed. Does the client then poll an unchanged job for ever?
- A4. `put_file` takes `file_id` from the URL and accepts anything `str.isalnum()` up to 40 characters. Try
  `CON`, `NUL`, `AUX`, `COM1` (reserved device names on Windows: the staged file is `incoming/<file_id>.md`),
  and non-ASCII alphanumerics.
- A5. `normalize_dest_path` strips surrounding whitespace before the name checks, while `_check_component`
  refuses names that end with a space. Decide from the docstring and decision 81 which is intended for
  `"x.md "`, `" x.md"`, `"a /x.md"`, `"a/ x.md"`.
- A6. Ids with fixed width. `new_job_id` formats the sequence as 4 digits and `JOB_ID` matches exactly 4:
  what happens at job 10000 (invisible jobs, reused numbers)? Version ids are `<doc_id>@v<4 digits>`.
  `check_rollback` orders jobs by string comparison of ids that start with a wall-clock time: what if the
  clock moves back, or two jobs are created in the same second by two processes (the sequence is read without
  a lock)?
- A7. The lock is a pid in a file. Cases: the machine restarts and another process now has that pid; the
  dataset folder is on a shared or synced drive and two machines use it; the CLI and the viewer run at once;
  `recover()` in one process while another is between `acquire_lock` and its first `save_job`.
- A8. Temporary files have fixed names (`<name>.tmp` in `stage_bytes`, `write_jsonl`, `write_json`). Two writers
  of the same file (progress saves from the worker, an edit from an API thread, a second process) share the
  temp name.
- A9. Manual interference: someone edits or deletes a file in `docs/` by hand, runs `depgraph g1` directly
  while a job is running (the CLI only checks that `LOCK` exists), or deletes `_kb/state.json`. What does the
  next plan, commit and rollback do, and is the message enough for a junior to recover?
- A10. There is no operation to delete, rename or move a document. A superseding document uploaded to a new
  path leaves the old page current (decision 95 only suggests). Record what the design cannot express and
  what that does to the research questions on superseding and conflicting documents.
- A11. Disk growth: every plan copies the whole `docs/` and runs a full ingest into `preview/`; every upload
  copies the whole run folder (embeddings included) into `snapshot/`; previews of jobs that are never finished
  and job folders are never removed; `keep_snapshots` prunes only after a success. Measure per job and
  project to 1,000 jobs.

### B. Identity, Unicode and cross-platform (`shared/ingest/markdown.py`, `commonmark.py`, `hugo.py`, `store.py`, `match.py`)

- B1. A section id is `doc_id#` + the slugs of its heading path. Rename one heading, add a new top heading,
  insert a second heading with the same text earlier in the page (duplicates get `~2` by position), change
  only the page title. For each: which ids change, what `diff.node_diff` and the plan report (removed + added
  versus changed), which DEPENDS edges are pruned, which inbound REFERENCES break, and whether the prompt
  inputs (page title, heading path) changed while `content_hash` did not, leaving stale judgements or vectors.
- B2. `slug()` applies NFKD and then removes everything that is not `\w`, whitespace or `-`. Thai vowels and
  tone marks above and below are combining marks, which `\w` does not match, while `heading_anchor` keeps them
  on purpose. Do different Thai headings collapse to the same slug and get told apart only by `~2`? Test Thai,
  Japanese, Arabic, emoji-only, punctuation-only (`"x"` fallback) and very long headings.
- B3. Characters that are delimiters in ids but legal in file names: `#`, `~`, `@v0001`, `=>` (used in
  `pair_id`), `%20`, spaces, a leading `-`. Upload `a#b.md`, `x@v0001.md`, `a~2.md` and follow the ids through
  G1, the diff, the versions file, Neo4j rows and the viewer.
- B4. Development is on Windows and runs are on macOS. Check: NFC versus NFD file names (`docs_sha256` keys
  come from the file system, `dest_path` is normalised to NFC, so can an existing NFD-named page be "new"?);
  names that differ only in case already present in `docs/` (`commonmark.path_index` lowercases and keeps the
  first); CRLF and BOM (the "unchanged" check compares raw bytes, `content_hash` compares normalised text);
  path length (a 200-character path plus `_kb/jobs/<id>/backup/docs/` or `history/<path>/v0001__...` against
  the Windows 260 limit).
- B5. Markdown robustness for the "any markdown, not only Kubernetes" goal: unclosed code fence, broken front
  matter (the parse error is returned and dropped in `parse_document`), headings inside block quotes, lists and
  HTML, setext headings, a page with only front matter, an empty heading, one 5 MB line, 10,000 headings,
  nesting six levels deep, tabs, mixed line endings. Use `hypothesis` to generate documents and assert: ingest
  never crashes, every unit id is unique, every parent exists, the text of the sections covers the body.

### C. Pipeline correctness and caches (`g1`..`g5`, `shared/llm.py`, `shared/depends.py`, `shared/embedding.py`)

- C1. Skip logic. G1 and G2 skip work when a fingerprint matches. For every input that changes an output
  (config values, `dataset.yaml`, site files, the versions file, the holdout file, tokenizer and model
  revision, prompt files, stage version strings such as `g1-v8`, environment overrides from `.env`), prove
  that changing it changes the fingerprint. A missing input means silently stale results.
- C2. The LLM cache stores an answer that does not parse, an empty answer and an answer cut at `max_tokens`
  exactly like a good one, for ever. The stop rule looks once, after the first `stop_check_calls` calls. What
  happens to a run whose server starts returning garbage at call 101 of 24,000, and how would anyone notice
  or clear the bad rows? The cache key has no `base_url`: two servers serving different builds under one
  model name share entries.
- C3. Untrusted text goes into prompts unchanged (`judge`, `extract_def_use`). With the fake client, check
  what a document can do with text such as "ignore the above and answer yes" plus a quote of itself: the
  evidence check only confirms that the quotes exist. Report it as a design risk (an uploaded page can create
  or suppress DEPENDS edges) and say what a real-model test would need.
- C4. `parse_json_object`, `strip_thinking`, `clean_quote`, `quote_found`, `normalise_term`, `singular`,
  `clean_terms`: property tests. Leads: terms that collapse together (`C++`, `C#`, `C`; `.NET` and `net`),
  the first balanced `{...}` not being the answer, evidence in tables or code, Thai after NFKC.
- C5. G4 removes its edge files at the start. If it then fails, does a later G5 load a graph with no
  cross-document DEPENDS and still pass its own checks? Same question for a G3 that stops on the stop rule.
- C6. G5 is delete-then-create with no uniqueness constraint. With the fake session: failure after the delete,
  failure between node batches, a retried batch after a lost acknowledgement (duplicates), two `run_id`s in
  one database, and what a viewer request sees in the middle of a load.
- C7. Determinism: run G0 and G1 twice on the fixtures and compare bytes; shuffle the file system listing
  order; check every tie-break (RELATED top-k with equal cosines, candidate ranking). Note where results can
  differ between machines (device, dtype `bfloat16`, BLAS) and whether a fingerprint would hide it.
- C8. Open calibration items in `docs/decisions.md` (85, 87, 88): thresholds tuned on e5 cosines are used with
  Qwen3 vectors. From the files of existing runs in `output/` (read only), report what each threshold actually
  selects. Do not tune anything.

### D. Scale (the owner's main worry: more documents, more uploads)

No large run is needed. Read the algorithms, measure on the 6-page and 419-page corpora with fakes, and project
to 10x and 100x (4,000 and 40,000 pages; about 40,000 and 400,000 sections). Give a table: step, complexity,
measured cost now, projected cost, and the first limit that is hit. Leads: G2's full cosine matrix; G4's dense
used-terms x defined-terms matrix in float64 and `np.argwhere`; G3 and G4 LLM calls (decision 94 already
estimates 15 to 25 hours at 4,158 sections); every upload rereads the whole corpus (G0 to G2), copies the run
folder, and reloads all of Neo4j; the DEPENDS round loops over the whole corpus even when the cache answers;
`tree()` hashes every file on each request; `add_file` rereads `units.jsonl` per file; node and relationship
limits of the Neo4j plan in use once Passage nodes are counted; a single SQLite connection per cache with two
processes writing.

### E. Data protection (an organisation rule, so treat findings here as high severity)

- E1. Follow one uploaded file that the scanner flags, and one that it misses, through every place its text can
  rest: `incoming/`, `preview/`, `backup/`, `snapshot/`, `history/`, the run folder, `job.json` and stage logs,
  the LLM cache (`request_json` holds the full prompt), the embedding cache, Neo4j, the viewer. Which copies
  survive cancel, a refused commit and a rollback? Is there any way to purge them?
- E2. Scanner recall and precision. Misses to try: other key formats, JWTs, connection strings, base64 blobs,
  phone numbers, card numbers, passport numbers, Thai text around the value. False alarms: run the scanner
  over the 419 Kubernetes pages (they contain example e-mail addresses and `password:` lines in YAML) and
  report how many pages could never be updated through upload. `init` never scans the pages already in `docs/`.
- E3. The viewer: which routes return document text, what protects them when the app is deployed with
  `vercel.json`, and whether the loopback and Origin checks in `api.cross_site_reason` hold for odd `Host`
  values (`localhost.`, `[::1]`, `127.0.0.1:8765@other`, missing header, `Origin: null`). Test with the
  FastAPI test client first, then against the running server in campaign G.

### F. The two repositories and the evaluation (`experiments/`, `kms-dataset/kubernetes/eval/`)

- F1. The labels in `expected.json` are unit ids such as `content/en/docs/...#slug/path#p1`, produced by the
  id algorithm that now lives in the other repository. Any change to `slug`, `id_prefix`, the Hugo rendering
  or the block splitter silently changes which labels resolve; `harness.py` drops labels that do not resolve.
  Measure how many of the gold ids resolve today on all 445 events, and write a test that fails when that
  number drops. Two path spellings are in use (`kubernetes/docs/...` and `content/en/docs/...`).
- F2. Nothing pins which state of `kms-dataset` a run used (the sibling folder is whatever is checked out, and
  the layout has no release tag). Check what `record_stage` and the corpus manifest record, and whether a
  result can be traced to dataset bytes.
- F3. Leakage. Prove by tracing file opens that building the graph never reads `eval/`. Check that masked
  links (RQ1) are gone from every text the model sees (Section, Passage, Document text, sibling links), and
  that no experiment script reads `test` ids while choosing settings.
- F4. Metric code is code: test `recall@k`, `precision@k`, reciprocal rank, tie handling, the bootstrap, the
  paired difference and the exclusion of the destination page against hand-computed cases, and mutate them
  (flip a comparison, off-by-one in k) to see whether the existing tests notice.
- F5. Evaluation validity. From `docs/decisions.md` 84 and 90 to 94 and the data card, list the threats that
  would make a reviewer doubt the numbers: judge answers that change with the seed at temperature 0, gold
  labels that disagree with each other, synthetic documents and labels written by one model family, labels
  that mark restated facts instead of dependents, settings chosen from 288 variants on a small dev split. For
  each, say what check or extra run would settle it. Report; do not redesign the research.
- F6. Consistency checks worth automating: `MANIFEST.json` against the files, `index.jsonl` against the event
  folders and `splits.json`, `kubernetes_test/` byte-equal to the same paths in `kubernetes/`.

### G. The running viewer and upload panel (`depgraph_viz`, `depgraph_upload/api.py`, `web/`)

Do this after campaigns A to F, so you know what to look for. The front end has unit tests for three modules
only; nothing drives the Upload panel in a browser, and the automated tests replace the stage subprocesses with
a double. This campaign uses the real server, real subprocesses and the real database.

Setup: make a scratch dataset folder (copy `tests/fixtures/datasets/mini-commonmark`, and separately the six
pages of `../kms-dataset/kubernetes_test`), and a scratch config copied from `config/data.yaml` with absolute
paths, `run_id: qa-viewer-01`, `upload.enabled: true`, and `paths.output` / `runs` / `cache` in the scratch
folder. Never point the viewer at `config/data.yaml` itself (`.claude/launch.json` does; do not use that entry).
Build the base graph with `g0`, `g1`, `g5` (G2 needs the embedding model and a GPU: if it cannot run here, say
so and test the upload round up to the step that fails, which is itself a recovery test), run
`depgraph-upload init`, build the front end, and start the viewer on a free port with
`DEPGRAPH_VIZ_UPLOAD_CONFIG` set to the scratch config. Use a browser tool if you have one; if not, drive the
same routes with an HTTP client against the running server and state clearly that the front end itself was
not exercised. Stop the server you started when you finish.

- G1. Viewer, read side: run picker, overview, search, expand, dependents, filters, layouts, a node with very
  long text, a run with zero nodes, a `run_id` that does not exist, the database unreachable (wrong port in a
  scratch env file is not allowed, since you may not write one: stop the test here and report it as not
  testable unless there is another way), and the node and edge caps (`max_nodes`, `max_edges`).
- G2. Upload panel, happy path end to end: new document, update of a document, plan, commit, the stage stepper
  while stages run, the result view, version list, rollback. After each step compare what the screen says with
  `job.json`, `state.json`, `versions.jsonl`, the files in `docs/` and the node counts in Neo4j.
- G3. Upload panel, unhappy paths: each lead of campaign A that has a user-visible side. In particular A3 (a
  rollback or retry refused inside the worker: does the panel wait for ever?), A4 (reserved names as file id),
  a file refused for secrets (built from fake values), a file over the size limit, 51 files, two browser tabs
  on the same job, a second commit while one runs, closing the tab during a run, killing the server during
  `g1` and starting it again (the recovery message and the buttons offered), a stage that exits 2, 3 and 4.
- G4. What a reader of the graph sees during an upload: G5 deletes the run before it loads it. Reload the
  viewer during the commit and during the rollback and record what is shown (empty graph, partial graph,
  error) and for how long.
- G5. Real subprocess behaviour on this machine that the doubles cannot show: Thai text in stage logs and
  error messages (the console code page is cp874), a job file being rewritten while the panel reads it
  (`replace_file` retries), a file in the run folder held open while a rollback removes the folder.
- G6. Security checks from E3 against the running server: odd `Host` and `Origin` values, a cross-site POST
  without a body, and which routes return document text without any check.

## 6. Severity

- Critical: data loss, a corrupted or unrecoverable knowledge base, a secret or personal data kept or exposed,
  a write to `kms-dataset`, a research number that is wrong without any signal.
- High: wrong graph or wrong evaluation result under realistic use; a state with no way out except editing
  files by hand.
- Medium: wrong behaviour on unusual input; a limit that will be hit at 10x.
- Low: confusing messages, documentation that disagrees with the code, missing tests for working code.

Also give each finding a likelihood (seen in normal use / needs unusual input or timing / theoretical) and say
when it starts to matter (now, at N documents, on the second machine, with a second user).

## 7. What to deliver

All under `docs/qa/`, on the branch `qa/2026-12-audit`:

1. `QA_REPORT.md`, written in Thai with code names and technical terms in English. First a one-page summary
   for the owner: the five findings to fix first and why, what was not tested and why, and what must be decided
   by a person. Then the baseline, the campaigns, and the scale table.
2. `findings.md`: one entry per confirmed finding with id (`QA-001`...), title, severity, likelihood, where
   (file and function), how to reproduce (command or test name), expected and actual behaviour, why it matters
   for this project, a suggested direction for the fix (one or two sentences, no patch), and the test that
   covers it.
3. `hypotheses.md`: every lead from section 5 and every idea of your own with its status (confirmed -> finding
   id, refuted with evidence, not testable here and what it would need).
4. `tests/qa/`: the new tests, marked `qa`, deterministic, offline, no GPU, each under a few seconds unless
   marked `slow`.
5. `01_system_map.md` from Phase 1, and `kms_dataset_hashes.txt` (before and after).

Finish with the exact commands to rerun everything, and the counts: leads examined, confirmed, refuted, open.
Report plainly what you could not do. Do not soften a finding and do not inflate one.

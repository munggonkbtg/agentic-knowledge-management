# Test plan for Phases 2-6 (waiting for the owner's go-ahead)

All new tests go in `tests/qa/`, marked `qa` (registered in `tests/qa/conftest.py`, so `pyproject.toml` is not
touched), offline, no GPU, no real LLM, no real Neo4j. A test that shows a defect asserts the correct behaviour and
is `xfail(strict=True, reason="QA-<id>")`. Every run writes only under pytest `tmp_path`. Fakes reused from the
suite: the `RunStage` double and service fixtures of `test_upload_service.py`, the scripted `httpx` client of
`test_llm_client.py`, the fake Neo4j session of `test_neo4j_store.py` / `test_g5_run.py`, fixed vectors, fixture
datasets `tests/fixtures/datasets/mini-{hugo,commonmark}`.

Each lead gets: hypothesis, cheapest refuting experiment, result (confirmed / refuted / not testable here) in
`hypotheses.md`.

## Phase 2: campaign A (upload state machine, locking, crash safety)

| tests | leads | technique |
| --- | --- | --- |
| `test_upload_stateful.py` | A1, I1-I5, I9 | `hypothesis.stateful.RuleBasedStateMachine` over create / add / update / remove / plan / commit / run / retry / decide / rollback / cancel, with a stage double that fails or exits 2/3/4 at random steps; invariants I1-I5 checked after every rule. Without `hypothesis`: a seeded random walk of the same rules (weaker, no shrinking) |
| `test_upload_crash_matrix.py` | A2, I6, I7 | parametrised injection of `KeyboardInterrupt` / `SystemExit` / `OSError` at: between two files in `commit_files`; after `write_records` before `committed` is saved; in `snapshot_output`; between `rmtree` and `copytree` in `restore_output`; in G5 after delete (stage double); inside `rollback` after docs restored and before the run folder. Then a new `UploadService`, then `retry` / `rollback`; assert byte-level state |
| `test_upload_api_worker.py` | A3 | FastAPI TestClient; make `rollback` raise `UploadRejected` inside the worker (lock held by a live pid); observe `GET /api/uploads/{id}` |
| `test_upload_names.py` | A4, A5, B3, B4 | `CON`, `NUL`, `COM1`, `ﾃｽﾄ`, `٣` as `file_id`; `"x.md "`, `" x.md"`, `"a /x.md"`, `"a/ x.md"`; `a#b.md`, `x@v0001.md`, `a~2.md` followed through plan, versions, G1 ids |
| `test_upload_ids_clock.py` | A6, I9 | `new_job_id(now=...)` with the clock moved back; two services in two threads/processes creating jobs in the same second; job 10000 |
| `test_upload_lock.py` | A7, A8 | stale pid reused by a live process (own pid of another thread / parent pid); temp-name collision of two writers of `job.json` (threads), `os.replace` failing on the k-th call |
| `test_upload_manual.py` | A9 | edit / delete a file in `docs/` by hand, delete `state.json`, run g1 while `LOCK` exists; read the next plan / commit / rollback messages |
| `test_upload_growth.py` (`slow`) | A11 | measure bytes per job on mini fixtures and on a copy of the 6-page and 419-page `docs/` in tmp; project to 1,000 jobs |
| report only | A10 | what delete / rename / move cannot be expressed; effect on RQ2/RQ6 |

## Phase 3: campaign B (identity, Unicode, cross-platform)

| tests | leads | technique |
| --- | --- | --- |
| `test_ids_heading_changes.py` | B1, I16 | rename a heading, add a top heading, insert a duplicate earlier, change only the title; record id changes, `node_diff`, pruned DEPENDS, broken inbound REFERENCES, prompt-input change without `content_hash` change |
| `test_slug_unicode.py` | B2 | Thai headings differing only in combining vowels/tones (`มี` / `มิ` / `ม`), Japanese, Arabic, emoji-only, punctuation-only, 5,000-char heading; count `~2` collisions |
| `test_cross_platform_paths.py` | B4 | NFD-named file already in `docs/` vs NFC `dest_path`; case twins already in `docs/`; CRLF / BOM versions of unchanged text; 200-char path + `_kb/jobs/<id>/backup/docs/` length vs 260 |
| `test_markdown_fuzz.py` | B5, I11 | `hypothesis` documents (fences, front matter, quotes, lists, HTML, setext, tabs, mixed EOL); assert no crash, unique ids, parents exist, coverage; plus fixed monsters (5 MB line, 10,000 headings) marked `slow` |

## Phase 4: campaign C (pipeline correctness and caches)

| tests | leads | technique |
| --- | --- | --- |
| `test_fingerprints.py` | C1, I14 | change each input one at a time (config values, `dataset.yaml`, site files, versions, holdout, tokenizer/model revision, prompt file, stage version, env overrides incl. `EMBEDDING_DEVICE`); assert fingerprint / cache key changes or record the gap |
| `test_llm_cache_poison.py` | C2 | scripted server: good answers, then garbage from call k; empty answer; `finish_reason=length`; check what is cached, whether the stop rule sees it, and the `base_url` sharing |
| `test_prompt_injection.py` | C3 | fake client that obeys "answer yes" in section text; show the evidence check passes on self-quotes. Reported as design risk |
| `test_text_helpers_props.py` | C4 | property tests of `parse_json_object`, `strip_thinking`, `clean_quote`, `quote_found`, `normalise_term`, `singular`, `clean_terms` (`C++`/`C#`/`C`, `.NET`/`net`, Thai NFKC, nested JSON) |
| `test_partial_stages.py` | C5 | G4 fails after removing its edge files, or G3 stops on the stop rule; then G5 with the fake session: does it pass with no DEPENDS? |
| `test_g5_faults.py` | C6, I12 | fake session failing after delete / between batches / duplicating a batch; two run ids |
| `test_determinism.py` | C7, I13 | G0+G1 twice on fixtures, shuffled `rglob` / `iterdir`; ties in RELATED top-k and candidate ranking |
| report only (read-only) | C8 | what `related.thresholds` and `term_match_min_cosine` select in existing `output/` runs |

## Phase 5: campaign D (scale) and E (data protection)

| tests | leads | technique |
| --- | --- | --- |
| `test_scale_probe.py` (`slow`) | D | time/memory of G0, G1 (with the tokenizer only if it is already cached locally; otherwise token counting is left out and noted), G2 cosine on random vectors, G4 matrix sizes, `tree()`, `add_file`, snapshot copy on 6 / 419 pages; table with complexity and 10x / 100x projection |
| `test_pii_trail.py` | E1, I8 | one flagged and one missed file (values built at run time) followed through `incoming/`, `preview/`, `job.json`, logs, `backup/`, `snapshot/`, `history/`, run folder, caches (fake LLM records the prompt), fake Neo4j, viewer; which survive cancel, refused commit, rollback |
| `test_scanner_recall.py` | E2 | generated fake JWT, connection strings, card numbers (Luhn-valid test ranges), phone numbers, passport-shaped strings, base64 blobs, Thai text around values; false alarms on the 419 Kubernetes pages (read-only) |
| `test_viewer_exposure.py` | E3 | TestClient: odd `Host` (`localhost.`, `[::1]`, `127.0.0.1:8765@other`, missing), `Origin: null`; which routes return text; `vercel.json` headers vs protection |

## Phase 6: campaign F (two repositories, evaluation)

| tests | leads | technique |
| --- | --- | --- |
| `test_gold_ids_resolve.py` (`slow`) | F1, I17 | ingest the 419 pages into tmp; count resolving gold ids over all 445 events (ids only, no scoring, labels read only to resolve); pin the count |
| report | F2 | what `record_stage` and the manifest record; can a result be traced to dataset bytes |
| `test_no_eval_reads.py` | F3, I15, I18 | monkeypatch `open` / `Path.read_bytes` during G0+G1 on the fixtures and on a copy layout with an `eval/` folder; masked-link leak scan over all texts; grep experiment scripts for `test` split use |
| `test_metrics_hand.py` | F4, I19 | hand-computed recall@k, precision@k, RR, ties, bootstrap, paired difference, destination exclusion; manual mutation run (flip comparison, k off by one) to see if the existing tests notice; mutations reverted, nothing committed |
| report | F5 | threats to validity and the check that would settle each |
| `test_dataset_consistency.py` | F6 | `MANIFEST.json` vs files, `index.jsonl` vs folders vs `splits.json`, `kubernetes_test/` byte-equal to `kubernetes/` |

## First targets (from reading, not yet run)

1. A rollback that dies after `restore_files` and before `restore_output` / `restore_file(state)` leaves the job
   `succeeded`, `state.json` not `stale` and `docs/` older than the corpus; `recover()` handles only `running` jobs,
   so a new job may start on a mixed knowledge base (A2, I7).
2. `check_rollback` orders jobs by id string; a clock moved back makes a later job look earlier, so the earlier job
   can be rolled back over it (A6, I6).
3. `slug()` drops Thai combining vowels and tone marks (`มี`, `มิ`, `ม` -> same slug), so distinct Thai headings get
   ids told apart only by `~2` order (B2, B1).
4. `normalize_dest_path` strips spaces before `_check_component` (A5): the docstring and decision 81 say names may
   not end with a space; the test suite says surrounding spaces are stripped. A person must pick one.
5. G2's fingerprint covers embeddings only; `EMBEDDING_DEVICE` is in no key, so vectors from two machines mix in
   one embedding cache without a signal (C7).

## Decisions needed before Phase 2

1. Go-ahead for Phases 2-6 as above.
2. May I add `hypothesis` as a **dev** dependency (`uv add --dev hypothesis`, changes `pyproject.toml` and
   `uv.lock` only)? Without it, A1 and B5 fall back to seeded random walks without shrinking.
3. Campaigns D, E2 and F1 ingest the 419 Kubernetes pages from `kms-dataset/kubernetes` (read-only, output in a
   temp folder, about a minute each). F1 reads `expected.json` labels of all 445 events, including `test`, only to
   check that ids resolve (rule 7 allows this). OK?
4. C8 reads existing run files in `output/` (read-only). OK?

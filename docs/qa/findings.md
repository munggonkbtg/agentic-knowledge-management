# Findings (QA audit 2026-12, branch `qa/2026-12-audit`)

One entry per confirmed defect. Each covering test asserts the correct behaviour and is marked
`xfail(strict=True, reason="QA-<id>")`, so it turns red on the day the defect is fixed (remove the marker then).
Evidence tests next to it pin today's behaviour.

Severity: Critical / High / Medium / Low. Likelihood: how often it happens in normal use today.
QA-004 is not used: that lead was refuted during the run and the id was dropped; the other ids were kept so test
markers stay stable.

| id | title | severity | likelihood | status (branch `fix/qa-2026-12`) |
|---|---|---|---|---|
| QA-001 | Process death during rollback leaves a mixed KB that says `in_sync` | High | Low | fixed `9dde7f4` (decision 107) |
| QA-002 | Rollback refused on the API worker is lost; the UI polls for ever | Medium | Medium | fixed `047cf83` (108) |
| QA-003 | File ids that differ only in case share one staged file | Low | Low | open (not this round) |
| QA-005 | Clock moved back lets an older rollback erase a newer version | High | Low | fixed `565a1e5` (109) |
| QA-006 | Two processes creating a job in the same second get one job id | Medium | Low | fixed `565a1e5` (109) |
| QA-007 | Job number 10000 is invisible and its id is reused | Low | Low | fixed `565a1e5` (109) |
| QA-008 | LOCK pid reused by another program after a restart: dead end | Medium | Medium | fixed `020d8f0` (110) |
| QA-009 | Cancel during the snapshot window is overwritten by the worker | Medium | Low | fixed `f4e7250` (111) |
| QA-010 | The hand-edit advice leads to G1 failures; the real way out is undocumented | Medium | Medium | fixed `960cb8b` (112) |
| QA-011 | Previews and snapshots of abandoned / failed jobs are never removed | Medium | High | fixed `390b949` (100) |
| QA-012 | Thai (and other combining-mark) headings make section ids positional | Medium | High for Thai pages | fixed `5238e8d` (105) |
| QA-013 | A page with an NFD file name can never be updated | Medium | Low | open (not this round) |
| QA-014 | Case twins already in `docs/` block both pages | Low | Low | open (not this round) |
| QA-015 | Unparseable LLM answers after the stop check pass and are cached for ever | High | Medium | fixed `59a3467` (102) |
| QA-016 | G5 after a failed G4 loads a graph without cross-document DEPENDS and passes | Medium | Medium | fixed `1036ddd` (104) |
| QA-017 | Term normalisation merges distinct terms (C++/C#/C; Thai vowels dropped) | Low | Medium | open (not this round) |
| QA-018 | G2 memory grows with the square of the section count (~33 GB at 10x) | High | Certain at 10x | open (not this round) |
| QA-019 | Secret / personal-data scan misses common shapes, false alarms on hashes | High | High | fixed `ac2c52a` + `2788f7d` (96) |
| QA-020 | No way to remove a personal value from every copy once uploaded | Medium | Medium | fixed `390b949` + `cd41c06` (100, 101) |
| QA-021 | Viewer read routes answer any Host header (DNS rebinding reads section text) | Medium | Low | fixed `f00ab79` (115) |
| QA-022 | Two RQ1 masks leave the hidden target visible through a sibling link (dataset) | Low | Certain | open (needs a change in kms-dataset) |
| QA-023 | Results do not record code, dataset or label versions | Medium | Certain | fixed `0c043da` (113) |
| QA-024 | Upload panel: one refused file drops every later file of the same pick, unnamed | Low | Medium | fixed `dc2f306` (98) |
| QA-025 | Upload panel: a flagged file leaves Upload enabled; the refusal shows out of view | Low | Medium | fixed `dc2f306` (98) |

---

## QA-001 Process death during rollback leaves a mixed KB that says `in_sync`
- **Severity** High. **Likelihood** Low (process killed, power loss, Ctrl-C during a rollback). **Starts to matter when** a rollback runs on a real KB; at K8s size the window is seconds (copying ~120 MB).
- **Where** `depgraph_upload/service.py` `UploadService.rollback` (between `restore_files` and `restore_output`); `recover()` handles only jobs left `running`.
- **Reproduce** `tests/qa/test_upload_crash_matrix.py::test_crash_in_rollback_after_docs_restored_*`: make `restore_output` raise `BaseException` (stands for the process dying) after `restore_files` ran, then build a new service (restart).
- **Expected** after restart the job is marked failed / the KB stale, and new jobs are refused until the rollback is finished or retried.
- **Actual** job stays `succeeded`, `kb_state` is `in_sync`, `docs/` holds the old files while the run folder (graph input) holds the new ones; `create()` is allowed. The plain `Exception` case is handled correctly.
- **Why it matters** the viewer and Neo4j show a graph that does not match the documents, and nothing says so.
- **Fix direction** mark the job `rolling_back` in `job.json` before touching files, and let `recover()` finish or flag such jobs.
- **Test** `test_crash_in_rollback_after_docs_restored_blocks_new_jobs` (xfail), evidence `..._leaves_a_mixed_kb_that_says_in_sync`.

## QA-002 Rollback refused on the API worker is lost; the UI polls for ever
- **Severity** Medium. **Likelihood** Medium (another process holds the LOCK, e.g. a CLI command). **Starts to matter when** CLI and viewer are used together.
- **Where** `depgraph_upload/api.py` worker thread; `web/src/upload/UploadPanel.tsx` polls while `following`.
- **Reproduce** `tests/qa/test_upload_api_worker.py`: LOCK held by a live pid, POST rollback.
- **Expected** the refusal is written into the job (as the retry path does: "not started: …").
- **Actual** job unchanged, server log says only "unexpected error"; the panel keeps polling.
- **Why it matters** the user waits for an action that never happens, with no message.
- **Fix direction** catch `UploadRejected` in the worker for rollback like for retry and record it in the job.
- **Test** `test_rollback_refused_inside_the_worker_is_reported_in_the_job` (xfail).

- **Live check (campaign G, Chrome)** a LOCK held by another live process, then Roll back in the panel: `POST …/rollback` → 202 Accepted, the worker logs `UploadRejected: the knowledge base is busy` as "unexpected error", the job stays `succeeded`, the panel shows nothing at all (no message, no change). Confirmed in the real UI.

## QA-003 File ids that differ only in case share one staged file
- **Severity** Low. **Likelihood** Low (the web client always sends `f001…`; needs a hand-made client). **Starts to matter when** another client uses the API.
- **Where** `depgraph_upload/store.py` file-id check (`isalnum`, ≤40) and `incoming/<file_id>.md`.
- **Reproduce** `tests/qa/test_upload_names.py::test_file_ids_that_differ_only_in_case_*`: ids `a1` and `A1`.
- **Expected** refused at create, or stored apart. **Actual** on Windows/macOS both write one file: the plan previews the wrong bytes; commit then fails non-retryably.
- **Fix direction** compare file ids case-insensitively at create (or generate them server-side).
- **Test** `test_file_ids_that_differ_only_in_case_do_not_share_a_staged_file` (xfail).

## QA-005 Clock moved back lets an older rollback erase a newer version
- **Severity** High. **Likelihood** Low (NTP correction, VM resume, manual clock change). **Starts to matter when** the machine clock jumps back between two uploads.
- **Where** `depgraph_upload/service.py` `check_rollback` compares job ids as strings (`<UTC>-<seq>`).
- **Reproduce** `tests/qa/test_upload_ids_clock.py`: fake clock, job A at 12:00, clock back, job B at 11:00, roll back A.
- **Expected** refused: B is later. **Actual** A rolls back; B's version disappears from `docs/` and `versions.jsonl` while B still says `succeeded`.
- **Fix direction** order jobs by a monotonic sequence stored in `_kb/` instead of the wall-clock id.
- **Test** `test_rollback_of_an_earlier_job_is_refused_after_the_clock_moved_back` (xfail).

## QA-006 Two processes creating a job in the same second get one job id
- **Severity** Medium. **Likelihood** Low. **Where** `depgraph_upload/jobs.py` job id (`<UTC second>-<seq>`, seq per process scan).
- **Reproduce** `test_upload_ids_clock.py::test_two_processes_creating_a_job_in_the_same_second_get_two_jobs`.
- **Expected** two jobs. **Actual** one id; the second `job.json` overwrites the first.
- **Fix direction** create the job folder with exclusive create (`mkdir` without `exist_ok`) and retry the next seq.
- **Test** that test (xfail).

## QA-007 Job number 10000 is invisible and its id is reused
- **Severity** Low. **Likelihood** Low (10 000 jobs in one second's prefix scheme only over a long life). **Where** `jobs.JOB_ID` regex allows 4 digits.
- **Reproduce** `test_job_number_10000_is_a_valid_job` / `..._is_invisible_and_reused`.
- **Expected** listed and unique. **Actual** 404, not listed, id reused.
- **Fix direction** allow `\d{4,}` (or a wider fixed width).
- **Test** `test_job_number_10000_is_a_valid_job` (xfail).

## QA-008 LOCK pid reused by another program after a restart: dead end
- **Severity** Medium. **Likelihood** Medium on Windows (pids are reused quickly after a reboot). **Starts to matter when** the server dies with a job running and the machine restarts.
- **Where** `depgraph_upload/store.py` LOCK liveness check (pid only); `recover()` skips a live pid.
- **Reproduce** `tests/qa/test_upload_lock.py`: LOCK pid = another live process.
- **Expected** a documented way out (pid + process start time, or a `--force-unlock`). **Actual** job stays `running`, KB `updating`; retry, rollback, create, depends all refused; only deleting `_kb/LOCK` by hand helps.
- **Fix direction** store the process start time (or a boot id) with the pid and treat a mismatch as dead.
- **Test** `test_a_lock_whose_pid_was_reused_after_a_restart_has_a_way_out` (xfail).

## QA-009 Cancel during the snapshot window is overwritten by the worker
- **Severity** Medium. **Likelihood** Low (narrow window, but larger at K8s size: snapshot copy ~120 MB). **Where** `service.run` / `service.cancel` (job still `queued` while the snapshot is copied).
- **Reproduce** `test_upload_lock.py::test_cancel_of_a_job_the_worker_has_started_is_not_lost`.
- **Expected** cancel refused or honoured. **Actual** cancel returns `cancelled`, then the worker saves `running`/`succeeded` over it: documents change after the user saw "cancelled".
- **Fix direction** set `running` before the snapshot, or re-read the job under the lock before each save.
- **Test** that test (xfail).

## QA-010 The hand-edit advice leads to G1 failures; the real way out is undocumented
- **Severity** Medium. **Likelihood** Medium (people edit `docs/` by hand). **Where** `plan.py` stale message ("run `depgraph g0` and plan again"); G1 version check.
- **Reproduce** `tests/qa/test_upload_manual.py`: edit a page in `docs/`, follow the advice, upload again.
- **Expected** the advice leads to a working upload. **Actual** plan passes, G1 fails on the version check on every later upload, rollback does not help. Re-uploading the edited bytes as an update of the same page works, but no message says so. Deleting `state.json` lifts the block and lets a job run over a failed one (evidence test).
- **Fix direction** change the message to the working path (upload the edited file as an update), or add a command that records a hand edit as a version.
- **Test** `test_following_the_hand_edit_advice_leads_to_a_working_upload` (xfail).

## QA-011 Previews and snapshots of abandoned / failed jobs are never removed
- **Severity** Medium. **Likelihood** High (every plan that is not committed). **Starts to matter when** the KB is K8s size: ~46 MB per abandoned preview, ~120 MB per failed job's snapshot; 10x → ~0.5 / 1.2 GB each.
- **Where** `service._cleanup` runs only after a success and only prunes snapshots (`upload.keep_snapshots`); job folders are never removed.
- **Reproduce** `tests/qa/test_upload_growth.py`.
- **Expected** an abandoned planned job's preview is removed by a later finished job (or after a time). **Actual** kept for ever.
- **Fix direction** prune previews of jobs that are no longer `planned`, and give failed / cancelled jobs the same retention as snapshots.
- **Test** `test_preview_of_an_abandoned_job_is_removed_when_a_later_job_finishes` (xfail).

## QA-012 Thai (and other combining-mark) headings make section ids positional
- **Severity** Medium. **Likelihood** High for Thai pages (the organisation's language). **Starts to matter when** Thai KB pages are uploaded and updated.
- **Where** `shared/ingest/markdown.py` `slug()`: NFKD then drop everything not `\w` → Thai vowel and tone marks (Mn/Mc) vanish: `มี`, `มิ`, `ม` → `ม`; also Japanese dakuten (`ガス` = `カス`), Devanagari matras, `C++`/`C#` → `c`, emoji → `x`. Collisions get `~2`, `~3` by position.
- **Reproduce** `tests/qa/test_ids_heading_changes.py`: add one Thai section on top of a page.
- **Expected** 1 section added, others unchanged (as the English control). **Actual** the plan reports 2 unchanged sections as changed: their ids now point at other text. Same with duplicate English headings inserted earlier (by design of `~n`, but rare in English).
- **Why it matters** DEPENDS of those sections are pruned and asked again (LLM cost), RQ3 diffs get noise, bookmarks/links by id move.
- **Fix direction** keep combining marks in the slug (NFC, keep `\p{M}`), as `heading_anchor` already does.
- **Test** `test_adding_a_thai_section_on_top_keeps_the_ids_of_unchanged_sections` (xfail).

## QA-013 A page with an NFD file name can never be updated
- **Severity** Medium. **Likelihood** Low (files from old macOS HFS+ or unzipped from it). **Where** `store.detect` / `path_key` (dest path normalised to NFC; existing doc id NFD).
- **Reproduce** `tests/qa/test_cross_platform_paths.py`: `guide/café.md` stored NFD.
- **Expected** an update of that page works. **Actual** 409 "differs … only in letter case; upload to '<NFD path>'", and uploading to that path is refused again.
- **Fix direction** match existing paths by `path_key` and write to the existing spelling.
- **Test** `test_an_nfd_named_page_can_be_updated` (xfail).

## QA-014 Case twins already in `docs/` block both pages
- **Severity** Low. **Likelihood** Low (made on a case-sensitive volume or by git on Linux). **Where** `store.detect`.
- **Reproduce** `README.md` and `readme.md` both current. **Expected** each updatable at its exact path. **Actual** both refused.
- **Fix direction** prefer an exact match before the case-insensitive collision check.
- **Test** `test_case_twins_already_in_docs_can_still_be_updated` (xfail).

## QA-015 Unparseable LLM answers after the stop check pass and are cached for ever
- **Severity** High. **Likelihood** Medium (server swapped / overloaded / context overflow during a long G3/G4 run). **Starts to matter when** a run has more calls than `depends.stop_check_calls` (100): every real run.
- **Where** `g3_depends_within.run_g3` / `g4_depends_cross` check the stop rule once, at call `stop_check_at`; `shared/llm.py` `LLMClient.call` stores every answer, parsed or not.
- **Reproduce** `tests/qa/test_llm_cache.py`: fake server answers well for 2 calls, garbage after (stop check at 2).
- **Expected** the run fails (or warns) on a high parse-error rate, and garbage is not served from cache after the server is fixed. **Actual** exit 0 with 50 % parse errors; the next run serves the 2 garbage answers from cache and never asks the fixed server. Only deleting rows from `cache/llm.sqlite` by hand helps.
- **Fix direction** do not cache answers with `parsed_json IS NULL` (or skip them on read), and apply the stop rule to the whole run as well.
- **Test** `test_garbage_after_the_stop_check_is_asked_again_once_the_server_is_fixed` (xfail).

## QA-016 G5 after a failed G4 loads a graph without cross-document DEPENDS and passes
- **Severity** Medium. **Likelihood** Medium (LLM down, VPN off). **Where** `g4_depends_cross.run_g4` deletes `edges_depends_cross.jsonl` before its first call; `g5_neo4j.run_g5` treats missing G3/G4 files as "none".
- **Reproduce** `tests/qa/test_partial_stages.py`: complete run, G4 with the LLM unreachable (exit 2), then G5.
- **Expected** G5 refuses or warns that G4 did not finish. **Actual** loads, all checks pass; the last good cross DEPENDS are gone from disk and from Neo4j.
- **Fix direction** write G4 output to a temp file and replace at the end; let G5 check that `record_stage` shows G3/G4 finished for the current G1 fingerprint.
- **Test** `test_g5_after_a_failed_g4_does_not_pass_silently` (xfail).

## QA-017 Term normalisation merges distinct terms
- **Severity** Low. **Likelihood** Medium on K8s-style docs. **Where** `g4_depends_cross.normalise_term` (`_NONWORD` drops `+`, `#`; Thai marks become spaces).
- **Reproduce** `tests/qa/test_text_helpers_props.py`: `C++`, `C#`, `C` → `c`; `ติด`, `ตัด` → `ต ด`.
- **Expected** distinct. **Actual** equal → exact-match score 1.0 → extra G4 candidates (LLM calls), not wrong edges by themselves.
- **Fix direction** keep `+#` and combining marks in the term key.
- **Test** `test_distinct_terms_do_not_normalise_to_the_same_form` (xfail, 5 cases).

## QA-018 G2 memory grows with the square of the section count
- **Severity** High. **Likelihood** Certain at about 10x the K8s corpus. **Starts to matter when** sections pass ~15–20k on a 16–32 GB machine.
- **Where** `shared/embedding.cosine_matrix` (float64 n×n), `g2_related.run_g2` (`sims[np.triu_indices(n)]`: two int64 arrays of n²/2 plus a copy), `select_pairs`.
- **Reproduce** `docs/qa/03_scale.md`; `tests/qa/test_scale.py`. Peak: 1000 → 19 MB, 4158 → 330 MB, 8000 → 1.2 GB.
- **Expected** roughly linear memory. **Actual** quadratic: ~33 GB at 41.6k sections.
- **Fix direction** compute top-k / threshold neighbours in row blocks (float32) and build the histogram from a sample.
- **Test** `test_g2_memory_does_not_grow_with_the_square_of_sections` (xfail).

## QA-019 Secret / personal-data scan misses common shapes and raises false alarms
- **Severity** High (organisation rule: no personal data or secrets in the graph). **Likelihood** High. **Where** `depgraph_upload/store.py` `SENSITIVE_PATTERNS`.
- **Reproduce** `tests/qa/test_pii_scanner.py` (fake values built at run time).
- **Expected** caught: Thai ID written with spaces (as printed on the card), passwords with symbols, `รหัสผ่าน:`, JWTs, `sk-…` keys, Google `AIza…` keys, Thai mobile numbers. **Actual** none caught. URL credentials are caught only by accident (as an e-mail).
- **Precision** 76 alarms on the 419 public K8s pages (secret_assignment 46 in 17 files, e-mail 22 in 10, bearer 3, private_key 1, Thai ID 4). The 4 Thai-ID alarms are digits inside hex hashes and Secret uids (the lookarounds exclude only digits). Because commit refuses any flagged file (422), up to 32 of those public pages cannot be uploaded unedited.
- **Fix direction** allow spaces in the Thai-ID pattern and exclude hex neighbours; add the missing shapes; give the owner an allow-list or reviewed override for known false alarms.
- **Test** `test_the_scan_misses` (7 xfail cases), `test_digits_inside_a_uuid_or_hash_are_not_a_thai_id` (3 xfail).

## QA-020 No way to remove a personal value from every copy once uploaded
- **Severity** Medium. **Likelihood** Medium (follows from QA-019). **Where** design: `_kb/history/`, `_kb/jobs/<id>/{incoming,preview,backup,snapshot}`, `cache/llm.sqlite` (`request_json`), Neo4j, embedding cache (vectors only).
- **Reproduce** `tests/qa/test_pii_trail.py`: a value the scan misses is uploaded, then the page is fixed; the value stays in `_kb/history/` and the job folders. A blocked upload (422) still leaves the value in `incoming/` and `preview/` of a job that is never removed (QA-011).
- **Expected** a documented purge that removes a value everywhere. **Actual** none; manual deletion in several places, some of which break rollback.
- **Fix direction** a purge command (history, jobs, LLM cache rows by text hash, reload G5) and remove `incoming/`/`preview/` of refused jobs. Needs an owner decision on rollback vs. erasure.
- **Test** evidence only (`test_a_value_the_scan_misses_stays_in_history_after_the_fix`, `test_a_blocked_upload_leaves_the_value_in_the_job_folder`).

## QA-021 Viewer read routes answer any Host header
- **Severity** Medium. **Likelihood** Low (the user must open a hostile page while the viewer runs). **Where** `depgraph_viz/app.py` / `api.py`: Host/Origin checks (`cross_site_reason`) guard only `/api/uploads` and `/api/kb`.
- **Reproduce** `tests/qa/test_viewer_exposure.py`: `GET /api/node` with `Host: attacker.example:8000` → 200 with full section text.
- **Expected** 403 like the upload routes. **Actual** 200 on `/api/node`, `/api/graph`, `/api/search`, `/api/runs`. After DNS rebinding the request is same-origin, so CORS does not help.
- **Fix direction** apply the loopback Host check to every `/api/` route when bound to loopback.
- **Test** `test_read_routes_refuse_a_foreign_host_header` (xfail).
- **Live check (campaign G, running server on 127.0.0.1)** `Host: evil.example` → 403 on `/api/kb/tree`, but 200 on `/api/node`, `/api/search`, `/api/capabilities` and the OpenAPI page `/api/docs`. Confirmed on the real server, not only in TestClient.

## QA-022 Two RQ1 masks leave the hidden target visible through a sibling link (dataset)
- **Severity** Low. **Likelihood** Certain (2 of 388 masks: 1 dev, 1 test). **Where** `kms-dataset/kubernetes/eval/rq1/link_masks.jsonl` (selection); `g1_structural.remove_link` removes only the exact href, and `validate_graph` checks leaks with the same rule.
- **Reproduce** `tests/qa/test_eval_labels.py::test_masked_links_with_an_unmasked_sibling_to_the_same_page` (slow, needs kms-dataset beside).
- **Expected** a masked target is not visible elsewhere in the same block. **Actual** a second link `page/#fragment` stays, in text and as a REFERENCES edge to a section of that page. `remove_link` also misses single-quoted titles, `<href>`, reference-style and unquoted HTML links (none used by current masks).
- **Fix direction** drop such masks in kms-dataset (or mask every link to the same page); make the leak check look for the page path, not the exact href.
- **Test** that test (pins the count).

## QA-023 Results do not record code, dataset or label versions
- **Severity** Medium. **Likelihood** Certain. **Where** `shared/common.stats_header`; `experiments/impact/results/*/summary.json`.
- **Reproduce** read any stats file or `summary.json`: only `run_id`, time, fingerprint and an absolute corpus path (which contains the author's Windows user name).
- **Expected** git commit of this repo and of kms-dataset, hash of the labels file and the config, so a number in a report can be traced to bytes. The corpus manifest already holds per-file sha256 (good).
- **Fix direction** add `code_commit`, `dataset_commit`, `labels_sha256`, `config_sha256` to `stats_header` and to the experiment summary; write paths relative to the repo.
- **Test** none (recorded by reading; an automated check would need a decision on the fields).

## QA-024 Upload panel: one refused file drops every later file of the same pick, unnamed
- **Severity** Low. **Likelihood** Medium (people pick a folder's worth of files; one large or non-UTF-8 file is common). **Where** `web/src/upload/UploadPanel.tsx` `addFiles` (a `for … await putFile` loop inside one `act()`; the first rejection ends the loop).
- **Reproduce** (campaign G, Chrome) choose 5 files at once: `secret.md`, a 5.6 MB file, a non-UTF-8 file, an empty file, a Thai page. Only `secret.md` is added; the panel says "file is larger than 5 MB" without a file name; the other three are not added and nothing says so. Each of them added alone gives a clear message ("file is not UTF-8 (byte 7)", "file is empty") or is accepted (the Thai page).
- **Expected** every acceptable file is added; each refused file is listed by name with its reason. **Actual** stop at the first refusal; reason without a name; the rest silently dropped.
- **Fix direction** add files one by one, collect `{name, reason}` for refusals, show them as a list; put the file name in the server's message.
- **Test** none (web UI; no frontend test harness in `tests/qa`). Recorded by hand in Chrome.

## QA-025 Upload panel: a flagged file leaves Upload enabled; the refusal shows out of view
- **Severity** Low. **Likelihood** Medium (every upload that the scan flags). **Where** `UploadPanel.tsx` review step; server `commit` refuses with 422.
- **Reproduce** (campaign G, Chrome) add a file the scan flags (fake value built at run time), set a type, Check: the file shows "Looks like it holds secret_assignment: remove it before commit" and the Plan repeats it, but Upload stays enabled. Clicking it: server 422 "remove secrets or personal data first: secret.md (secret_assignment)", shown at the top of the panel while the user is at the bottom next to the button; nothing visible changes near the button.
- **Expected** Upload disabled while a flagged file is in the job (the server refuses anyway), or the refusal shown next to the button. **Actual** button enabled; refusal out of view. The server side is correct (nothing written to `docs/`).
- **Fix direction** disable Upload when any file has a sensitive flag, with the reason as its title; scroll the error into view.
- **Test** none (web UI). Recorded by hand in Chrome.

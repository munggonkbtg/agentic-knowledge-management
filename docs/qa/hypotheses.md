# Hypotheses (every lead from the master prompt, plus my own)

Status: **confirmed → QA-id** / **refuted** (with the evidence) / **open** (not testable here, or a person must
decide; says what it would need). Tests named are in `tests/qa/`.

## Campaign A: upload service

| lead | hypothesis | status | evidence |
|---|---|---|---|
| A1 | A random sequence of upload / depends / rollback / retry / decide breaks a KB invariant (I1–I5) | refuted | `test_upload_stateful.py` (hypothesis state machine): 25×10 derandomised in the suite, plus one 200×15 randomised run (~140 s): no violation |
| A2 | A crash at a step boundary leaves the KB inconsistent | confirmed → QA-001 (rollback, process death); other boundaries refuted | `test_upload_crash_matrix.py`: commit between files, after versions written, snapshot copy, inside g1/g2/g5, between rmtree and copytree of restore_output: all recover or roll back; plain `Exception` in rollback is handled |
| A3 | Errors on the API worker thread are lost | confirmed → QA-002 (rollback); refuted for retry | `test_upload_api_worker.py`: retry writes "not started: …" |
| A4 | Reserved / odd file names break staging | reserved names refuted; confirmed → QA-003 (case-only file ids) | `CON.md`, `NUL.md` are ordinary files on Windows 11 build 26300; non-ASCII alnum ids fine on NTFS |
| A5 | Whitespace in paths is handled one way | open: a person decides | `test_upload_names.py`: `"x.md "` and `" x.md"` stripped; `"a/ x.md"` keeps the space; file name `"x.md "` refused. Not wrong, inconsistent |
| A6 | Job ids from the wall clock are unsafe | confirmed → QA-005, QA-006, QA-007 | `test_upload_ids_clock.py` (fake clock) |
| A7 | The LOCK can strand the KB | confirmed → QA-008 | `test_upload_lock.py` |
| A8 | Concurrent writers corrupt `job.json` | confirmed → QA-009 (cancel window); shared temp name refuted as separate issue | the only concurrent writers are the QA-009 window or CLI + API on one draft |
| A9 | Hand edits of `docs/` and stages run by hand are unsafe | confirmed → QA-010; hand edit caught at plan (refuted part); `depgraph g1` while LOCK only warns (design, recorded) | `test_upload_manual.py` |
| A10 | Delete / rename / move of a page | open: not in the design | no operation exists; a person decides whether it is needed (report only) |
| A11 | Disk use grows without bound | confirmed → QA-011 | `test_upload_growth.py`; sizes measured on `output/exp-impact-01` |

## Campaign B: ids, Unicode, markdown

| lead | hypothesis | status | evidence |
|---|---|---|---|
| B1 | Heading changes move ids of unchanged sections | confirmed → QA-012 | `test_ids_heading_changes.py`; renaming a heading = remove + add (by design); title-only change DOES mark the page's sections pending (that sub-lead refuted) |
| B2 | `slug()` loses characters of non-Latin scripts | confirmed (part of QA-012) | Thai `มี`/`มิ`/`ม` → `ม`; `ガス` = `カス`; `कि` = `का` = `क`; `C++` = `C#` = `c`; emoji → `x`; `heading_anchor` of an emoji heading is `''` |
| B3 | Delimiter characters in names (`#`, `@`, `~`, `=>`) break ids | refuted for the pipeline; low note for experiments | `#` pages link as `%23`; `>` refused; `experiments/mentions.py` `split("#")[0]` gives the wrong doc for a `#` page name (experiments only) |
| B4 | Windows / macOS path differences | confirmed → QA-013 (NFD), QA-014 (case twins); CRLF/BOM recorded; path length open | `test_cross_platform_paths.py`; `LongPathsEnabled=1` on this machine, so the 260-char limit cannot be shown; arithmetic: ~52 (root) + ~40 (`_kb/jobs/<id>/preview/dataset/docs/`) + 200 (max path) ≈ 292 > 260 on a default Windows |
| B5 | Odd markdown crashes ingest or breaks id rules | refuted | `test_markdown_fuzz.py`: 300 derandomised (suite) + 3000 random documents: no crash, unique ids, parents exist, sections cover the body; 5 MB line 0.9 s; one page with 10 000 headings 21.6 s (quadratic per page, low) |

## Campaign C: stages, caches, LLM

| lead | hypothesis | status | evidence |
|---|---|---|---|
| C1 | Some input that changes output is missing from a fingerprint / cache key | refuted | `test_fingerprints.py`; `EMBEDDING_DEVICE` left out on purpose (documented, last float digits only) |
| C2 | The LLM cache keeps bad answers | confirmed → QA-015; base_url not in key (decision 57, by design: risk recorded) | `test_llm_cache.py` |
| C3 | Text in a document can steer the judge | open: needs a real model | with an obedient fake model a planted "answer yes" plus self-quotes passes the evidence check (`test_a_section_can_quote_itself_as_evidence_for_a_yes`); a real test needs a held-out injection set and the judge server (owner's yes) |
| C4 | Text helpers mis-handle edge cases | confirmed → QA-017; others refuted | `test_text_helpers_props.py`: `parse_json_object` round-trips; `quote_found` finds verbatim ≥8 chars; `clean_terms` distinct + limit. Design note: the first `{…}` wins over a later final answer |
| C5 | G5 after a partial G3/G4 loads a wrong graph silently | confirmed → QA-016 | `test_partial_stages.py` |
| C6 | G5 faults corrupt Neo4j | refuted (documented risk) | failure after the delete leaves the run empty (README/plan know it); a duplicated batch fails the count check and a rerun repairs; other run_ids untouched |
| C7 | Output depends on hash seed / order | refuted | `test_determinism.py`: identical corpus under `PYTHONHASHSEED` 1 and 4242 on all 3 fixtures |
| C8 | RELATED thresholds are fragile | observation (not a defect) | `output/dev-pods-01` (read only): cosines in [0.78, 0.975]; 0.90 → 664 edges, 0.92 → 175, 0.94 → 26. The loaded criterion `top_k:5` avoids it |

## Campaign D: scale

| lead | hypothesis | status | evidence |
|---|---|---|---|
| D1 | Something grows faster than linear | confirmed → QA-018 (G2 memory); per-page heading parse quadratic (low) | `docs/qa/03_scale.md`, `test_scale.py` |
| D2 | LLM time at 10x / 100x | open: needs seconds per call from the real server | call counts are in `03_scale.md` (G3 27k pairs at 419 pages, linear) |

## Campaign E: personal data and exposure

| lead | hypothesis | status | evidence |
|---|---|---|---|
| E1 | A personal value survives in copies after it is removed | confirmed → QA-020 | `test_pii_trail.py` |
| E2 | The scan misses common shapes / raises false alarms | confirmed → QA-019 | `test_pii_scanner.py`; 76 alarms on the 419 public pages (counts only, no values printed) |
| E3 | The viewer exposes text to other sites | confirmed → QA-021; upload routes refuted (guarded) | `test_viewer_exposure.py`; security headers present (CSP, XFO, nosniff, no-store) |

## Campaign F: evaluation validity

| lead | hypothesis | status | evidence |
|---|---|---|---|
| F1 | Gold ids do not resolve in the corpus | refuted | `test_eval_labels.py`: 445 events, 909 units, 0 unresolved, 0 missing destination docs |
| F2 | Results cannot be traced to code / data versions | confirmed → QA-023 | stats and `summary.json` fields |
| F3 | `eval/` leaks into the graph | `eval/` reads refuted (only `dataset.holdout`); confirmed → QA-022 (dataset masks) | `test_eval_labels.py` |
| F4 | Metric code is wrong | refuted | `test_impact_metrics.py` hand values; 7/7 mutations on a copy of `harness.py` killed (identity control survives) |
| F5 | Validity threats | open: report | 122 events (37 dev / 85 test) with no gold are skipped, so false alarms on no-impact uploads are never measured; labels are synthetic events; `dest-grid` / `graph-grid` tuning ran on dev only (good) and test once |
| F6 | Dataset is internally consistent | refuted except QA-022 | F1 + F3 checks; `kms-dataset/data/` is git-ignored v0.2 leftovers (hashed, not used) |

## Campaign G: the running viewer and upload panel (Chrome on this PC, real server, real stages, real Neo4j)

Setup deviation: G2 ran on CPU with the embedding model the cache already held (`Qwen/Qwen3-Embedding-0.6B`, offline), not the project default; the LLM base URL pointed at a closed port so no LLM call could be made. Runs `qa-viewer-01` (mini-commonmark copy, upload on) and `qa-viewer-02` (kubernetes_test pages copy, read only).

| lead | hypothesis | status | evidence |
|---|---|---|---|
| G1 | The read side breaks on odd input | refuted for what was tried; parts not tested | run picker, search (heading and text; regex characters literal; Thai query), node details, unknown run → empty graph 200, unknown node → 404, `limit` 0 / -5 / 99999 → 422, `q` empty / 5000 chars → 422. Not tried: expand, dependents, layouts, filters, Export PNG beyond a look; database unreachable (not testable: would need a scratch env file). UX note: the page opens on the owner's run `data-01` while Upload belongs to `qa-viewer-01` (the panel says "into run qa-viewer-01") |
| G2 | The happy path disagrees with disk or Neo4j | refuted | new page + update (the "Use as update" suggestion works); plan 2 added / 1 changed; stepper; result table = `job.json`, `state.json` (`depends_pending`, 3 sections), `versions.jsonl` (5), `docs/` (4) and Neo4j (18 → 25); rollback: `docs/` byte-identical to the fixture, versions 3, `in_sync`, Neo4j 18. Minor: after rollback the result view still shows the job's Before/After table |
| G3 | User-visible sides of campaign A are broken | confirmed → QA-024, QA-025; QA-002 confirmed live; the rest refuted | QA-002: LOCK held by a live process, Roll back → 202, nothing shown, job unchanged. Clear messages for: not UTF-8, empty file, 51 files ("A job holds at most 50 files"), second commit from a second tab ("job … is running; wait for it"), DEPENDS with the LLM unreachable (names the URL and `depgraph check-llm`). Server stopped during g1: job left `running`, KB `updating`, LOCK with a dead pid; after restart the panel shows "Stopped at g1. interrupted during g1: the process ended" with Retry and Roll back; Retry finished the job. Not tried: stages exiting 3 and 4 (no safe way without the LLM); A4 reserved names (the browser always sends `f001…`; covered in campaign A) |
| G4 | Readers see an empty or partial graph during an upload | refuted at this size; open at K8s size | node count of `qa-viewer-01` polled every 0.5 s through a commit and a rollback: 18 → 25 → 18, never 0 or partial. G5 deletes and then loads, so the window exists; at 18–33 nodes it is shorter than the poll. Needs a K8s-size run to measure |
| G5 | Real subprocesses on Windows break on Thai text or busy files | Thai logs refuted; the rest open | `runner.py` sets `PYTHONIOENCODING=utf-8` for every stage and opens the logs as UTF-8; Thai section ids and texts came through G1/G2/G5 correctly (and showed QA-012 live: `thai.md#การตงคา/ม`, `…/ม~2`). Not tried: a job file rewritten while read, a run-folder file held open during rollback (needs a second program holding the file at the right moment) |
| G6 | Host / Origin checks have holes on the real server | confirmed → QA-021 (live); the rest refuted | `/api/kb/tree`: 403 for `Host: localhost.`, `evil.example`, `127.0.0.1:8791@evil.example`, `127.0.0.1.nip.io`, no Host; 200 for `[::1]:8791` (loopback, correct). `POST /api/uploads`: 403 for `Origin: null`, `Origin: http://evil.example`, `Sec-Fetch-Site: cross-site`; 201 for a `text/plain` POST with no Origin and no Sec-Fetch headers (only an old browser or a non-browser client sends that; it makes an empty draft job). `/api/node`, `/api/search`, `/api/capabilities`, `/api/docs` answer `Host: evil.example` with 200 |

## My own leads

| lead | status | evidence |
|---|---|---|
| O1 Baseline tooling is clean | refuted in part: `ruff format --check` fails on `docs/references_design.md` (Python blocks inside markdown) | `00_baseline.md` (Low, tooling) |
| O2 The three "failing" tests in the pytest cache are real | refuted | stale `lastfailed`: two renamed tests and one never-committed parameter |
| O3 An existing test holds a Thai-ID-shaped number that passes the checksum | open: a person decides | `tests/test_upload_store.py` lines 133, 134, 140 (value not copied here). Cannot tell if it belongs to anyone; safer to generate it from the formula at run time as `tests/qa/test_pii_scanner.py` does |
| O4 QA-004 | withdrawn: refuted during the run; id not reused | — |
| O5 The title-only change leaves stale DEPENDS (first numbered QA-013) | refuted | `test_ids_heading_changes.py::test_a_title_only_change_marks_the_pages_sections_for_the_depends_round`; id QA-013 then given to the NFD finding |

## Counts

- Leads examined: 46 (A1–A11, B1–B5, C1–C8, D1–D2, E1–E3, F1–F6, G1–G6, O1–O5).
- Confirmed: 22 leads, giving 24 findings (QA-001 … QA-025 without QA-004): A2, A3, A4, A6, A7, A8, A9, A11, B1,
  B2, B4, C2, C4, C5, D1, E1, E2, E3, F2, F3, G3, G6.
- Refuted: 15 (A1, B3, B5, C1, C6, C7, F1, F4, F6, G1, G2, G4, O2, O4, O5), plus the refuted parts of A2, A3, A4, A8, A9, B1, G3, G5, G6.
- Open: 9 (A5, A10, C3, C8, D2, F5, G5, O1, O3), plus the B4 path-length part, G1's untried parts and G4 at K8s size.

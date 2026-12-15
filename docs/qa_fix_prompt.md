# Fix prompt: QA audit 2026-12

**Status: done 2026-12-15** (decisions 96–117; see `docs/qa/FIX_LOG.md`). Kept as a record; do not run it again:
the branches it names no longer exist and its decision numbers are taken.

How to use: open Claude Code in `agentic-knowledge-management` on branch `qa/2026-12-audit` and say:
"Read docs/qa_fix_prompt.md and follow it." Everything below the line is addressed to Claude Code.

---

## 1. The job

The QA audit is finished: `docs/qa/QA_REPORT.md`, `docs/qa/findings.md` (QA-001 to QA-025) and the tests in
`tests/qa/`. You are now the engineer who fixes the findings below, in the order given, with the owner's
decisions of 2026-12-15 (section 3). Read `findings.md` for each id before you touch code: it names the file,
the reproducing test and a fix direction. Where this file and `findings.md` disagree, this file wins, because
it carries the owner's decisions.

The owner is a junior engineer working alone. Prefer the smallest change that makes the test pass and keeps the
behaviour easy to explain. Do not refactor around a fix.

## 2. Rules

1. Never open, print or copy `.env` or `.env.*` (except `.env.example`). Never print a key, token or password.
2. No personal data and no real secrets in code, tests, fixtures or reports. Test values are built at run time
   (string concatenation; Thai ID numbers from the checksum formula with a fixed seed), as
   `tests/qa/test_pii_scanner.py` does.
3. `kms-dataset/` is read-only. QA-022 needs a change there: do not make it; leave it listed as open.
4. No real LLM calls. Neo4j may be used, in run ids that start with `qa-` only; remove them when done.
5. Do not write to `data/`, `output/`, `runs/`, `cache/`, `judge_check/`, `model_check/` in the repository.
6. Never run or tune anything on the `test` split of the evaluation data.
7. Work on a new branch `fix/qa-2026-12` made from `qa/2026-12-audit`. No push, no history rewriting.
8. One commit per finding (or per decision), message starting with the id, e.g. `QA-015: ...`.
9. A fix is done when: the `xfail` marker of its test is removed and the test passes; the whole suite passes
   (`uv run pytest -q`), and `uv run ruff check .`, `uv run ruff format --check src tests experiments` and
   `uv run mypy` are clean; and a numbered decision is added to `docs/decisions.md` (continue from 96) saying
   what changed and why, in the style of the existing entries. Baseline before you start: 677 passed, 32 xfailed.
10. Existing tests may be changed only where a decision in section 3 changes the intended behaviour; say which
    in the commit message. Never weaken a test to make it pass.
11. Output files, record schemas, ids and cache keys of existing runs must not change unless the fix says so.
    When a stage's output changes, bump that stage's version string so fingerprints change too.
12. Stop and ask when: a fix needs a behaviour choice that section 3 does not settle; an existing test fails
    and you cannot explain it from your change; or a step is marked "design first" below.

## 3. The owner's decisions (2026-12-15)

| # | Topic | Decision |
|---|---|---|
| D1 | QA-020, personal data already in the system | Add a purge command. A purged version can no longer be reached by rollback; record that it was purged. |
| D2 | QA-019, false alarms of the scan | A per-file override by a person, with a reason, recorded in the job. No global allow-list. |
| D3 | QA-015, bad LLM answers in the cache | Keep caching as it is. Apply the stop rule over the whole run, and add a command that removes bad rows. |
| D4 | F5, events without gold | Add a false-alarm metric, reported next to recall. |
| D5 | 13-digit numbers in `tests/test_upload_store.py` (lines 133, 134, 140) | Replace them with numbers generated from the formula at run time. No history rewrite. |
| D6 | Delete / rename / move of a document | Add delete only, with an optional `replaced_by`. Version nodes of a deleted document leave the graph; the records stay in the versions file and `_kb/history/`, so a rollback can bring it back. |
| D7 | Whitespace in upload paths | Refuse every path whose any part starts or ends with whitespace, with a message that says which part. No silent trimming. |
| D8 | `base_url` and the LLM cache key | Key unchanged (decision 57 stands). Record the server (`base_url`) in each new cache row. |

## 4. Batches, in order

### Batch 1. Data protection (organisation rule; do this first)

- **QA-019 scan recall and precision.** Add the shapes the tests list (Thai ID written with spaces, passwords
  with symbols, `รหัสผ่าน:`, JWT, `sk-` and `AIza` keys, Thai mobile numbers) and stop counting digits inside
  hex strings and uids as a Thai ID. Rerun the scan over the 419 Kubernetes pages (read only) and put the
  before and after counts per kind in the decision entry. Report kind and count only, never the matched text.
- **D2 override.** A flagged file can be committed only when a person has overridden every flagged kind for
  that file with a non-empty reason. Store on the job file: kinds, reason, time. Reach it from the CLI
  (`depgraph-upload override <job_id> <file_id> --reason "..."`) and one API route guarded like the other
  upload routes. Replacing the file's bytes clears the override. The plan warning and the commit refusal say
  how to override. Carry the reason into the version record's note so it survives the job folder.
- **QA-025** (panel): Upload is disabled while a flagged file has no override, with the reason shown beside
  the button; the override is entered in the file row. **QA-024**: add files one by one and list each refused
  file by name with its reason.
- **D5**: replace the literal numbers in `tests/test_upload_store.py`.
- **QA-011 and the first half of QA-020**: remove `incoming/` and `preview/` of a job when it is cancelled or
  its commit is refused for sensitive content, and prune previews of abandoned jobs and snapshots of failed
  jobs with the same retention as `upload.keep_snapshots`.
- **D1 purge. Design first.** Write `docs/purge_design.md` (one page) and stop for the owner's yes. It must
  answer: what the unit of a purge is (proposal: one stored version of one document, plus every job that
  carried those bytes); every place the text rests and how each is cleared (`_kb/history/`, job folders
  `incoming` / `preview` / `backup` / `snapshot`, rows of `cache/llm.sqlite` whose `request_json` holds text
  of that version, embedding cache rows found by recomputing their keys from the text, the run folder and
  Neo4j through a rebuild); that the current version cannot be purged (upload the corrected page first); how
  the version record is marked (`purged`, time, reason, content removed); that rollback to or across a purged
  version is refused with a clear message; a dry run by default that lists what would be removed and a flag
  to execute; and what cannot be reached (backups outside the repository, other machines' caches).

### Batch 2. LLM results that can be trusted

- **QA-015 with D3.** The stop rule (`depends.stop_max_rate`) is checked at `stop_check_calls` as today and
  again at the end of each LLM step of G3 and G4 over all calls; over the limit means exit 3 and no edges
  loaded. Add `depgraph cache-clean`: lists (default) or deletes (`--yes`) cache rows with no parsed answer
  or with `done_reason` `length`, optionally limited to one prompt version or model. Cache keys and the
  caching of unparsed answers stay as they are; `tests/test_llm_client.py` pins the keys and must not change.
- **D8.** Add a nullable `base_url` column to the cache table (migrate an existing file in place with
  `ALTER TABLE`; old rows stay null) and fill it for new rows.
- **QA-016.** G4 (and G3) write their edge and judgement files to temporary names and replace the real files
  only when the step finishes; a failed run leaves the previous files. G5 refuses, with exit 3 and a message
  that names the stage, when the recorded G3 / G4 results do not belong to the current nodes.

### Batch 3. Identity

- **QA-012 slug.** Keep combining marks in `slug()` so different Thai headings get different ids. Hard
  constraint: every id of every ASCII-only heading stays byte-identical. Proof required before the commit:
  `tests/test_golden_k8s.py` and `tests/qa/test_eval_labels.py` (909 gold ids resolve) pass unchanged, and a
  full ingest of `../kms-dataset/kubernetes` into a scratch folder gives the same `units.jsonl` unit ids as
  before the change (compare the sorted id lists). Bump the ingest version string. State in the decision
  entry that ids of pages with Thai (or other combining-mark) headings change once, so such pages must be
  re-ingested and their DEPENDS judged again.
- **D7 whitespace.** One rule in `normalize_dest_path` and `normalize_filename`. Update the tests that pinned
  the old mixed behaviour.

### Batch 4. Upload robustness

In this order: **QA-001** (a rollback is marked in `job.json` before files are touched, and `recover()`
finishes or flags it); **QA-002** (a refusal inside the worker is written into the job for rollback and
decision as it is for retry, and the panel shows it); **QA-005, QA-006, QA-007** together (a monotonic job
sequence kept in `_kb/` and taken under the lock guard; job order by that sequence, not by the clock; ids of
existing jobs still load); **QA-008** (the lock records the process start time with the pid; a mismatch means
dead); **QA-009**; **QA-010** (the message points to the path that works).

### Batch 5. Evaluation. Design first.

- **D4 false alarms.** The impact methods rank; they do not decide what to flag, so a false-alarm count needs
  a cut-off. Write `docs/false_alarm_metric.md` (one page) and stop for the owner's yes. Proposal to start
  from: choose the cut-off on `dev` only (for example the score that reaches a fixed recall on the scorable
  dev events), then report, for the events with no gold, the mean number of sections flagged and the share of
  events with none flagged. Say which methods have scores that can be compared between events (RRF scores are
  rank-based and may not be) and what to do for those that do not. Nothing is run on `test`.
- **QA-023 provenance.** Add `code_commit`, `dataset_commit`, `labels_sha256`, `config_sha256` to the stage
  stats header and the experiment summaries, and write paths relative to the repository.

### Batch 6. Delete a document (D6). Design first.

Write `docs/delete_design.md` (one page) and stop for the owner's yes. It must cover: how a delete is asked
for (a file action inside an upload job, so one job can add the replacement and delete the old page, with the
optional `replaced_by` path); what the plan shows (sections removed, links of other pages that will break,
DEPENDS edges dropped); the versions file (a record that marks the document deleted, with `replaced_by`; no
current version afterwards); G1 (no Document, Section, Passage or Version node for a deleted document);
rollback (restores the file, the records and the graph); a later upload to the same path (a new version that
continues the numbering); and how purge (D1) treats a deleted document.

### Batch 7. Viewer and housekeeping

- **QA-021**: the loopback Host check applies to every `/api/` route when the server is bound to loopback; the
  Vercel deployment must keep working (say how you checked).
- **CI**: a GitHub Actions workflow that runs ruff, mypy, pytest (without the `embed` extra; say which tests
  skip) and the web unit tests on push. Fix the `ruff format --check` failure on `docs/references_design.md`
  by scoping the check to code folders.

### Not in this round

QA-018 (G2 memory; matters at about ten times the current corpus), QA-003, QA-013, QA-014, QA-017, QA-022
(needs a change in `kms-dataset`). Leave their tests and markers as they are.

## 5. What to deliver

After each batch, append to `docs/qa/FIX_LOG.md` (in Thai, code names in English): which ids were fixed, the
commit of each, the suite result (passed / xfailed), anything you chose that the owner should know, and what
is still open. At the end, update the status column of the table in `docs/qa/findings.md` (fixed in which
commit, or open), and give the final counts and the exact commands to rerun the checks. Say plainly what you
could not do.

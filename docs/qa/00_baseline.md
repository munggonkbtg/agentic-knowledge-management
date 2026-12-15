# Phase 0: baseline (2026-12-15)

Machine: Windows 11 Home 10.0.26300, Git Bash, `PYTHONIOENCODING=utf-8`. Branch `qa/2026-12-audit` cut from
`upload-versions` at `65886ce`. No judgement in this file beyond what the commands show.

## Commands and results

| command | version | result |
| --- | --- | --- |
| `uv sync --extra embed --extra viz` | uv 0.9.17, Python 3.11.14 | ok, exit 0 ("Resolved 97 packages, Audited 72"); GPU wheels installed without trouble, so `embed` was kept |
| `uv run pytest -q` | pytest (from uv.lock) | **587 passed** in 42 s, exit 0 |
| `uv run pytest -q --cov` | | 587 passed in 63 s; **total 94 %** line+branch (5,662 statements, 241 missed, 1,458 branches, 133 partial) |
| `uv run ruff check .` | ruff 0.17.6 | all checks passed, exit 0 |
| `uv run ruff format --check .` | ruff 0.17.6 | **exit 1**: 1 file would be reformatted, `docs/references_design.md` (Python code blocks inside the markdown); 157 files formatted |
| `uv run mypy` | mypy 2.4.1 | no issues in 69 source files, exit 0 |
| `npm ci` (in `web/`) | node 22.14.0, npm 10.9.2 | 108 packages, 0 vulnerabilities, exit 0 |
| `npm test` (vitest run) | | 3 files, **15 tests passed** |
| `npm run typecheck` | | exit 0 |
| `npm run build` | | built in 4.4 s, exit 0 (writes the git-ignored `web/dist/`) |

Lowest coverage (line %): `depgraph_viz/__main__.py` 0, `g0_corpus.py` 72, `depgraph_viz/db.py` 76,
`shared/envcheck.py` 80, `depgraph_upload/cli.py` 83, `shared/embedding.py` 84, `depgraph_viz/app.py` 88.
Front end: only 3 test files (`api/client.test.ts`, `api/uploads.test.ts`, `graph/merge.test.ts`); the Upload panel
components (`UploadPanel`, `FileTable`, `StageStepper`, `ResultView`, `DecisionView`) have no test.

Protected folders (`data/ output/ runs/ cache/ judge_check/ model_check/`): a listing of every file with mtime
and size hashed before and after the whole Phase 0 run gives the same sha256
(`e0ca32d9...`): the existing suite writes nothing there.

## The three tests recorded as failing

`.pytest_cache/v/cache/lastfailed` (mtime 2026-12-15 14:38, before commits `88f59d6` 14:40 and `65886ce` 14:49):

| recorded node id | today | explanation |
| --- | --- | --- |
| `test_viz.py::test_search_leaves_passages_out` | **does not exist** | renamed to `test_search_leaves_passages_and_versions_out` in `8b7f6a4` (2026-12-09, Version nodes); passes |
| `test_upload_store.py::test_path_traversal_and_bad_paths_are_refused[x.md ]` | **does not exist** | the parameter `"x.md "` is in no commit (`git log -G` finds nothing): it was an uncommitted edit that was later removed. The current list has `"dir /x.md"` (passes); `test_good_dest_path` asserts that `" guide/new/page.md "` is accepted and stripped. So the old failure was the test, written against the trailing-space rule of `_check_component`, meeting `normalize_dest_path`'s `.strip()`. Which behaviour is intended is lead A5 (Phase 2). |
| `test_g4.py::test_term_in_every_document_is_never_matched` | **does not exist** | the test now is `test_term_in_every_document_ranks_last_but_still_matches`, which matches decision 89 ("a term in every page of a two- or three-page corpus is still matched"). The old name described the rule before decision 89; the test was changed, not the code broken. Passes |

pytest keeps `lastfailed` entries for node ids it no longer collects, so the three entries survive every green run
(they are still in the file after today's 587-pass run). They are stale, not failures. Confirmed: none of the
three reproduces.

## Process findings from Phase 0 (to be filed in `findings.md`)

- **No CI.** There is no `.github/`, no other CI configuration and no pre-commit hook. The five commands above are
  run by hand; `docs/audit_2026-12.md` says the import rules are "not enforced in CI". Nothing stops a red commit.
- **`ruff format --check` is red** on this branch: the newest ruff formats Python blocks inside markdown,
  and `docs/references_design.md` is not formatted. Either the docs are excluded or formatted; today the
  documented "all five commands pass" acceptance criterion (upload plan 6.1) is not met.
- **Stale `lastfailed`**: the prompt's three "failing" tests were cache artefacts; anyone using `pytest --lf`
  reruns nothing useful. Low.
- The 445 incoming-document events, 419 pages and the Thai-ID literal in `tests/test_upload_store.py`
  (`test_sensitive_patterns_find_matches_touching_thai_text` uses a 13-digit number that passes the checksum) are
  noted for campaign E; whether that number belongs to anyone cannot be told from here.

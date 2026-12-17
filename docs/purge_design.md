# Purge design (D1, QA-020), for the owner's yes

Status: approved by the owner 2026-12-15 (all four proposals); built, decision 101.

## What a purge is

`depgraph-upload purge <doc_path> <version> --reason "..."` removes **one stored version of one document**
(the bytes the uploader regrets) from every place this repository keeps it. Default is a **dry run**: it prints
what would be removed (paths, sizes, row counts; never the text) and changes nothing. `--yes` executes. It runs
as a job of kind `purge` under the LOCK, like an upload, so it is recorded, refused while another job runs, and
visible in `list`.

- **The current version cannot be purged.** Upload the corrected page first (a normal update), then purge the old
  version. The refusal says exactly that.
- Version 1 made by `init` can be purged like any other non-current version.

## Which jobs carried those bytes

Let C be the job that created version v and R the job that replaced it (both from the versions file). Every
job from C to R (inclusive, in job order) touched v's text:

| job | where v's text rests |
|---|---|
| C | `incoming/<file>.md`, `preview/` (docs copy), and `docs/` itself until R |
| every job after C up to R | `snapshot/run/` (units, passages of the corpus while v was current), `preview/`, `backup/` |
| R | `backup/` (the file R replaced = v), `snapshot/` |
| DEPENDS jobs in between | `snapshot/files/` (G3 / G4 files: they quote the text; removed, decision 128) |
| jobs after R | the G3 / G4 judgement files in `snapshot/` (rows about the document removed, decision 128) |

The purge removes `incoming/` of v's file in C, and `preview/`, `snapshot/`, `backup/` of every job from C to R.
Their `job.json` stays (ids, sizes, sha256, kinds and counts only) and gets `purged_versions: [<doc>@<v>]`.

## Every place the text rests, and how it is cleared

| place | how |
|---|---|
| `_kb/history/<doc>/v000N__...md` | deleted |
| job folders C..R | as in the table above |
| `cache/llm.sqlite` rows whose `request_json` holds v's text | v's bytes are ingested in memory (same code as G0/G1) into sections; a row is deleted when its `request_json` contains the text of a section of v that is **not** also a section of a version that stays (rows for unchanged sections hold text that is still in the KB, so they are kept and not asked again) |
| `cache/embeddings.sqlite` | keys recomputed from v's passages with `embedding.cache_key(cfg.embedding, embed_input(...))` for the current embedding config; matching rows deleted. Vectors of other configs cannot be found (listed as not reachable) |
| run folder `output/<run_id>/` and Neo4j | the G3 / G4 judgement files can still quote v: every row about the document is removed (decision 128). The rest holds only current versions, so v's text is not there after R; the purge job then runs g1 and g5 so the Version node shows the purge (below) |

## How the record is marked

The version record keeps `doc_id`, `order`, `created_at`, `job_id`, `content_hash` (so the numbering and the chain
stay whole) and gets `purged: {at, reason, by_job}`. Its `history_path` stays as a string (where it was) but the
file is gone. Because a heading or title can itself hold the value, `heading_path` and `sections_added /
changed / removed` of that record are emptied (the Version node then shows the document's current title). The
`note` (decision 97) is kept. New fields are left out of the JSON when empty, as `note` is, so files without a
purge keep their bytes.

## Rollback

Refused, with a message that names the purged version, for: a job whose rollback would make v current again (R),
and any job whose rollback needs a snapshot or backup the purge removed (C..R). The message reads like:
`job X cannot be rolled back: version 3 of guide/setup.md was purged on 2026-12-20 (reason: ...)`. Jobs after R
can still be rolled back; the purge's marks stay in the versions file (decision 129).

## What cannot be reached (said in the dry run and in the result)

Backups or copies outside this repository (file-system backups, OneDrive / Time Machine, a zip someone made), other
machines' `cache/` folders, Neo4j's own backups and transaction logs (Aura snapshots), the LLM server's own logs,
browsers that showed the section in the viewer, and git history if anyone committed files from `data/`
(git-ignored today). The purge result lists these as "not reachable from here".

## Questions for the owner

1. LLM cache rows of **unchanged** sections are kept (their text is still in the KB). Yes?
2. `heading_path` and the section lists of the purged record are emptied. Yes, or keep them unless the value is in
   a heading?
3. The purge job runs g1 and g5 only (seconds; no DEPENDS change). Yes?
4. CLI only for now (no panel button, no API route). Yes?

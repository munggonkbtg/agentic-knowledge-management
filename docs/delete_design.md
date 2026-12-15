# Deleting a document (D6): design

Status: **proposal, waiting for the owner's yes**. Nothing is built. D6: delete only (no rename or move), with an
optional `replaced_by`. The deleted document's Version nodes leave the graph; its records stay in the versions file
and `_kb/history/`, so a rollback can bring it back.

## How a delete is asked for

A delete is an entry of an **upload job**, next to its files. One job can add the replacement page and delete the
old one, so the knowledge base never shows both pages, or neither.

- The job gets `deletes: [{dest_path, replaced_by?, reason}]`. It is a list of its own, not a `JobFile` without
  bytes: a file keeps its size and sha256 invariants. The panel shows the entries as rows of the same table, marked
  **Delete**.
- Ways to add one:
  - API: `POST /api/uploads/{job}/deletes`;
  - CLI: `depgraph-upload delete <job_id> <path> --reason "..." [--replaced-by <path>]`;
  - panel: a **Delete a page** control that picks from the current documents.
  
  A `DELETE` on the entry removes it again while the job is a draft.
- Refused at plan:
  - a path that is not in `docs/`, or has no current version (outside the scope when `init` ran);
  - a path that a file of the same job also writes;
  - a path deleted twice;
  - `reason` empty;
  - a `replaced_by` equal to the deleted path, or one that will not be a current document once the job is
    committed: it must be in `docs/` now, or written by this job, and not deleted by it.
- A job with only deletes is allowed.

## What the plan shows (per delete)

- **Sections removed:** every section id of the page, read from the run's corpus. These go into `sections_removed`.
- **Links that will break:** each section of another page with a link to the deleted page (its REFERENCES edges
  in the run's G1 output), as source section, href and count. If `replaced_by` is given, the list says the link
  could point there instead; links are never rewritten by the tool.
- **DEPENDS edges dropped:** counts of G3 and G4 edges with an end in the page. The prune step removes them, as
  for a changed section.
- **RELATED edges** of its sections, by count. G2 recomputes these.

## Versions file

The delete does not add a record. The current (last) version of the page gets:
- `is_current: false`;
- `history_path`: the page's bytes are copied to `_kb/history/` exactly like a replaced version;
- four new optional fields: `deleted_at`, `deleted_by_job`, `delete_reason` and `replaced_by` (a path under
  `docs/`).

Like the purge fields, these are left out of the JSON when empty, so every existing file stays byte-identical. A
deleted document has **no current version**; the record validator refuses `deleted_at` on a current record.

I chose this over a separate "tombstone" record: a tombstone would need a fake `content_hash`, and it would use
up a version number.

## Commit, G1 and G5

- **Commit.** The page is copied to `backup/docs/` and `history/`, then removed from `docs/`; empty folders are
  removed too. The backup manifest gets a `deleted` list (empty by default, so old manifests still read).
- **G0 and G1.** The page is no longer in `docs/`, so G0 and G1 produce no Document, Section or Passage node for it.
  `build_versions` already keeps only the records of documents present, so its Version nodes go too. No G1 change is
  needed beyond a test, and the G1 version string is unchanged.
- **Prune and G5.** Prune drops the DEPENDS edges, the removed sections leave `pending_sections`, and G5 reloads
  the run as for any upload.

## Rollback

The existing mechanism already covers it:
- `restore_files` copies each `deleted` path back from `backup/docs/` and removes the history copy.
- The versions file comes back from its backup (the record is current again, and the fields above are gone).
- The run folder comes back from the snapshot, and G5 reloads.
- The order rule still holds: a later job that still stands must be rolled back first.

## A later upload to the same path

It is a **new version that continues the numbering**: if the deleted page had versions 1–3, the new page is
version 4 and is current. Version 4 SUPERSEDES version 3 in the graph, so the history reads through the delete.
- `add_versions` today refuses a document that "has versions but none is current". It will allow that when the
  last record has `deleted_at`.
- The plan detects the path as `new_knowledge` (no file in `docs/`) and says "this path was deleted in job X
  (version 3); this upload becomes version 4".

## Purge (D1) and a deleted document

- A deleted document has no current version, so **every** version of it can be purged, including the last one.
  That removes its history file and the copies in the delete job's `backup/`. The record keeps its number and the
  delete and purge fields.
- The delete job then carries the purged version (`purged_versions`), so its rollback is refused with the purge
  message: after a purge, the delete is final. This is the D1 rule unchanged.

## Not in this design

- Rename and move: D6 says delete only. Delete with `replaced_by` plus an upload of the new path covers a move,
  but section ids change.
- Rewriting links in other pages.
- Deleting pages that hold eval labels: the plan does not check `kms-dataset` labels.

## Questions for the owner

1. Should `reason` be required (as for purge and override), or optional?
2. Should the plan **refuse** a delete that breaks links from other pages, or only list them? I propose only
   listing them.

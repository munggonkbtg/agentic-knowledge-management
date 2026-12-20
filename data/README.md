# data/: your own Markdown

`config/data.yaml` builds the graph from this folder. Everything here except this README is git-ignored.

```
data/
├── dataset.yaml     optional: dialect, scope rules, id_prefix (see src/depgraph/ingest/dataset.py)
└── docs/            your .md files, any sub-folders
    ├── intro.md
    └── guide/setup.md
```

- Only files under `data/docs/` are read; this README is not part of the graph.
- A page's id is its path under `docs/` (`guide/setup.md`), so keep paths stable between runs.
- Links between pages need no settings. Relative file links (`[Setup](guide/setup.md)`,
  `[x](setup.md#install)`), site links copied from a docs site (`/docs/guide/setup/`, `https://site.io/docs/...`,
  `.html`), front matter `aliases`/`slug`, Notion and Confluence page ids and `[[wikilinks]]` all resolve. A site's
  path prefix (`/docs/`) and its own hosts are learned from the pages' links; G0 lists what it learned
  (`ingest.links_learned`). A link that matches two pages is left out (`ambiguous`), never guessed. To pin the
  rules, set `links: {base_paths: [docs], site_hosts: [site.io]}` in `dataset.yaml`.
- Without `dataset.yaml`: plain CommonMark, every `*.md` is a document. Files that are not `.md` are skipped. If the
  pages use Hugo shortcodes (`{{< note >}}`), G0 says so (`dialect_hint`); add `dialect: hugo` to render them.
- Text is read as UTF-8. Thai, English and mixed pages all work; G4 asks for terms as the text writes them.
- Set `domain: <subject>` in `dataset.yaml` (e.g. `domain: insurance products`): G4's def-use prompt names it, so
  the LLM lists that subject's concepts. Without it the prompt says "the subject of these documents".

Build the graph (stages one at a time; see the main README):

```
uv run depgraph --config config/data.yaml g0 --no-env
uv run depgraph --config config/data.yaml g1
```

After adding or changing files, run again from `g0`.

## Uploads

`depgraph-upload` (or the viewer's **Upload** button) adds and updates files in `docs/` for you, keeps every
earlier version, and runs the stages: `init` once, then `add`, `plan`, `commit`; `depends` for the DEPENDS round
(needs the LLM server); `rollback` undoes the latest job. Its own files live in `_kb/`:

```
data/_kb/
├── versions.jsonl   every version of every document; G1 turns it into Version nodes
├── state.json       kb_state (in_sync, updating, depends_pending, stale) and the sections waiting for DEPENDS
├── LOCK             held while a job writes (a `depgraph` stage run by hand meanwhile prints a warning)
├── history/         the bytes of every replaced version: <path>/v0001__<time>__<sha8>.md
└── jobs/<job_id>/   job.json, the uploaded files, plan preview, backups, snapshot, a log per stage
```

Do not edit `_kb/` by hand. A copy of `docs/` changed by hand (not through upload) makes the next `plan` stop with
409 until you run `g0` again.

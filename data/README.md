# data/: your own Markdown

`config/data.yaml` builds the graph from this folder. Everything here except this README is git-ignored.

```
data/
├── dataset.yaml     optional: dialect, scope rules, id_prefix (see src/depgraph/shared/ingest/dataset.py)
└── docs/            your .md files, any sub-folders
    ├── intro.md
    └── guide/setup.md
```

- Only files under `data/docs/` are read; this README is not part of the graph.
- A page's id is its path under `docs/` (`guide/setup.md`), so keep paths stable between runs.
- Links between pages are relative file links (`[Setup](guide/setup.md)`, `[x](setup.md#install)`).
- Without `dataset.yaml`: plain CommonMark, every `*.md` is a document. Files that are not `.md` are skipped.
- Text is read as UTF-8.

Build the graph (stages one at a time; see the main README):

```
uv run depgraph --config config/data.yaml g0 --no-env
uv run depgraph --config config/data.yaml g1
```

After adding or changing files, run again from `g0`.

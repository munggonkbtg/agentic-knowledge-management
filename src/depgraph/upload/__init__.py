"""Document upload for the knowledge base in `data/`.

Files arrive in a job, are checked and previewed with ingest (dry-run), then committed into `<dataset>/docs/` with
the old version moved to `<dataset>/_kb/history/` and a line added to the versions file. The graph is updated by
running the `depgraph` stages again, as subprocesses: this package never imports `depgraph.pipeline`, and only
`api.py` may import FastAPI.
"""

"""Document upload for the knowledge base in `data/` (docs/upload_plan.md, decisions 77-82).

Files arrive in a job, are checked and previewed with ingest (dry-run), then committed into `<dataset>/docs/` with
the old version moved to `<dataset>/_kb/history/` and a line added to the versions file. The graph is updated by
running the `depgraph` stages again. This package imports only `depgraph.core` and `depgraph.shared`, never a stage
or the CLI; only `api.py` may import FastAPI.
"""

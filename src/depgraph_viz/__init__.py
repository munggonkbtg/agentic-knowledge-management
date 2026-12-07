"""Read-only web viewer for the graphs that G5 loads into Neo4j (decision 64).

Kept outside `depgraph` on purpose: the pipeline package holds only the CLI, the stages, `core/` and `shared/`
(tests/test_architecture.py). This package may import `depgraph.shared.neo4j_store`; nothing in `depgraph` imports it.
"""

"""Document dependency graph: markdown documents -> sections, links, RELATED and DEPENDS edges -> Neo4j.

Packages, lowest first (tests/test_architecture.py enforces who may import whom):
core (config, errors, run files) < ingest, graph < clients < pipeline, upload < viewer.
"""

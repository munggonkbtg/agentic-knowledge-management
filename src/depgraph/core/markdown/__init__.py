"""Markdown -> documents, units (document > section > block) and CONTAINS/REFERENCES edges.

Ported from kms-dataset v0.2 (`mdtext.py`, `parse.py`, `graph.py`) so that ids, text and edges stay identical;
everything that belongs to one markup dialect (Hugo shortcodes, site URLs) lives in `depgraph.core.dialects`.
"""

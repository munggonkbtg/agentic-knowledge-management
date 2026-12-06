"""Golden test on real Kubernetes pages: ingest must reproduce the kms-dataset v0.2 corpus records for them.

tests/fixtures/datasets/k8s-golden/ holds 13 pages of kms-dataset `kubernetes/docs/` (CC BY 4.0, (c) The
Kubernetes Authors) with 13 kinds of Hugo shortcode, tabs, mermaid, figure, glossary tooltips, HTML links and one
CRLF file, plus the dataset's `dataset.yaml` and `_site/i18n/en.toml`. tests/fixtures/golden/k8s/ is their
expected corpus. When it was written (decision 54) it was checked against v0.2's `data/processed/k8s`: documents
and units equal the v0.2 records of these pages in every field, and edges equal the v0.2 edges whose ends are both
in the fixture. The full corpus (419 pages) was checked the same way (with the former `parity-check` command).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from depgraph.pipeline.ingest import run_ingest

FIXTURES = Path(__file__).parent / "fixtures"


def test_k8s_pages_match_the_golden_corpus(tmp_path):
    tiktoken = pytest.importorskip("tiktoken")
    try:
        tiktoken.get_encoding("o200k_base")
    except Exception as e:  # first use downloads the encoding; n_tokens is part of every unit
        pytest.skip(f"tiktoken o200k_base not available offline: {e}")
    stats = run_ingest(FIXTURES / "datasets" / "k8s-golden", tmp_path)
    assert stats["files"]["documents.jsonl"] == 13
    for name in ("documents.jsonl", "units.jsonl", "edges.jsonl"):
        got = (tmp_path / name).read_text(encoding="utf-8").splitlines()
        want = (FIXTURES / "golden" / "k8s" / name).read_text(encoding="utf-8").splitlines()
        assert got == want, name  # byte for byte, line by line (pytest names the first differing line)


def test_crlf_page_is_stored_as_at_the_source():
    page = FIXTURES / "datasets" / "k8s-golden" / "docs" / "tasks" / "administer-cluster" / "topology-manager.md"
    assert page.read_bytes().startswith(b"---\r\n")  # .gitattributes keeps fixture bytes (-text)

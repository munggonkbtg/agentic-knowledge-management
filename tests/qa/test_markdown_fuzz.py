"""B5 / I11: ingest of generated markdown never crashes, ids are unique, every parent exists, and the sections'
raw text covers the body."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from depgraph.shared.ingest import build_corpus
from depgraph.shared.ingest.dataset import decode, open_source
from depgraph.shared.ingest.markdown import split_front_matter

WORDS = st.sampled_from(["alpha", "beta", "Pod", "ภาษาไทย", "มี", "ガス", "🚀", "C++", "x", "", "a b", "**bold**",
                         "[link](other.md)", "[anchor](#beta)", "`code`", "<b>hi</b>"])  # fmt: skip
LINE = st.one_of(
    st.builds(lambda k, w: "#" * k + " " + w, st.integers(1, 7), WORDS),
    st.builds(lambda w: w, WORDS),
    st.sampled_from(["", "===", "---", "```", "```python", "~~~", "> quote", "> # heading in quote", "- item",
                     "- # heading in list", "1. one", "<div>", "</div>", "<!-- comment -->", "| a | b |",
                     "|---|---|", "\tTabbed", "    indented code", "<details><summary>s</summary>", "</details>",
                     "#", "##", "# ", "#nospace", "{{< note >}}", "{{< /note >}}"]),
)  # fmt: skip
EOL = st.sampled_from(["\n", "\r\n", "\r"])


@st.composite
def documents(draw: Any) -> bytes:
    lines = draw(st.lists(LINE, max_size=25))
    fm = draw(st.sampled_from(["", "---\ntitle: T\n---\n", "---\ntitle: [unclosed\n---\n", "---\nonly\n"]))
    eol = draw(st.lists(EOL, min_size=1, max_size=3))
    out = fm
    for i, ln in enumerate(lines):
        out += ln + eol[i % len(eol)]
    bom = draw(st.booleans())
    return (b"\xef\xbb\xbf" if bom else b"") + out.encode("utf-8")


def _ingest(data: bytes) -> tuple[list[dict[str, Any]], str]:
    root = Path(tempfile.mkdtemp(prefix="qa-md-"))
    try:
        (root / "docs").mkdir()
        (root / "docs" / "page.md").write_bytes(data)
        (root / "docs" / "other.md").write_bytes(b"# Other\n\ntext\n")
        _, units, _, _ = build_corpus(open_source(root))
        return [u for u in units if u["doc_id"] == "page.md"], decode(data)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _squash(s: str) -> str:
    return "".join(s.split())


def check(data: bytes) -> None:
    units, text = _ingest(data)
    ids = [u["unit_id"] for u in units]
    assert len(ids) == len(set(ids)), "duplicate unit ids"
    known = set(ids)
    assert all(u["parent_id"] is None or u["parent_id"] in known for u in units), "missing parent"
    body = split_front_matter(text)[1]
    sections = sorted((u for u in units if u["unit_type"] == "section"), key=lambda u: u["order"])
    covered = _squash("".join(u["raw_text"] for u in sections))
    assert covered == _squash(body.replace("\r", "\n")) or not _squash(body), "sections do not cover the body"


SETTINGS = settings(max_examples=300, deadline=None, derandomize=True,
                    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])  # fmt: skip


@SETTINGS
@given(documents())
@example(b"# A\r\rtext\r## B\rmore\r")  # old-Mac line endings
@example(b"```\n# not a heading\n")  # unclosed fence
@example(b"---\ntitle: x\n---\n")  # only front matter
def test_ingest_of_generated_markdown(data: bytes) -> None:
    check(data)


@pytest.mark.slow
@pytest.mark.parametrize("make", [
    lambda: ("x" * 5_000_000).encode(),
    lambda: "".join(f"# H{i}\n\ntext {i}\n" for i in range(10_000)).encode(),
    lambda: "".join("#" * (i % 6 + 1) + f" level {i}\n\nbody\n" for i in range(600)).encode(),
], ids=["5MB-line", "10k-headings", "deep-nesting"])  # fmt: skip
def test_large_documents(make) -> None:  # type: ignore[no-untyped-def]
    import time

    t = time.perf_counter()
    check(make())
    assert time.perf_counter() - t < 120

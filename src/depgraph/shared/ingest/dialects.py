"""Markup dialects: what differs between markdown repositories (shortcodes, site URLs, link forms).

A dialect is a bundle of plain functions, built once per ingest from the dataset spec and the raw files. There is
no class hierarchy: `DIALECTS` maps the `dataset.yaml` name to a builder. Adding a dialect = one module plus one
entry here; adding a dataset never needs either.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from depgraph.shared.ingest.dataset import DatasetSpec

Link = dict[str, str]  # form, kind, href, anchor_text, raw_link


@dataclass(frozen=True)
class SiteData:
    """Everything a dialect may look at, read by ingest/dataset.py (the dialect itself does no I/O)."""

    spec: DatasetSpec
    front_matter: Mapping[str, dict[str, Any]]  # doc_id -> front matter of EVERY markdown file under docs/
    site_files: Mapping[str, str]  # path under site_dir -> text (only the files the spec names)


@dataclass(frozen=True)
class Dialect:
    name: str
    render: Callable[[str, Counter[str] | None], str]  # dialect markup -> plain markdown, before text.clean()
    tag_only: Callable[[str], bool]  # a span that is only markup tags (merged into a neighbour block)
    only_closers: Callable[[str], bool]  # a span that is only closing tags (joins the previous block)
    extract_links: Callable[[str, dict[str, Any]], list[Link]]  # (raw markdown, reference defs) -> links
    resolve: Callable[[str, str, str], tuple[str | None, str]]  # (kind, href, source doc_id) -> (doc_id, method)
    anchor_of: Callable[[Link], str | None]  # the #fragment a link points at, if it names a section


def build_dialect(site: SiteData) -> Dialect:
    from depgraph.shared.ingest import commonmark, hugo

    builders: dict[str, Callable[[SiteData], Dialect]] = {"commonmark": commonmark.build, "hugo": hugo.build}
    return builders[site.spec.dialect](site)


def site_files_needed(spec: DatasetSpec) -> list[str]:
    """Paths under site_dir the dialect reads (missing files are treated as absent)."""
    if spec.dialect == "hugo":
        return [p for p in (spec.hugo.i18n_file, spec.hugo.redirects_file) if p]
    return []

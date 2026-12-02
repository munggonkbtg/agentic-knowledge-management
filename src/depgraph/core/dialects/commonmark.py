"""Plain CommonMark repositories (the default when a dataset has no dataset.yaml).

Links are file paths: `other.md`, `../guide/setup.md#install`, `/guide/setup.md` (from the docs root), or a folder
with `README.md` / `index.md` / `_index.md`. Text is used as written (no markup is rendered away).
"""

from __future__ import annotations

import posixpath
from collections import Counter
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote, urlsplit

from depgraph.core.dialects import Dialect, Link, SiteData
from depgraph.core.markdown.links import default_anchor_of, markdown_and_html_links
from depgraph.core.markdown.text import classify_href

INDEX_FILES = ("README.md", "index.md", "_index.md")


def path_index(doc_ids: Iterable[str], id_prefix: str) -> dict[str, str]:
    """Lowercase path relative to docs/ (without `.md`, and folder form for index files) -> doc_id."""
    idx: dict[str, str] = {}
    for doc_id in doc_ids:
        rel = doc_id[len(id_prefix) :]
        stem = rel[:-3] if rel.lower().endswith(".md") else rel
        idx.setdefault(stem.lower(), doc_id)
        folder, _, name = rel.rpartition("/")
        if name in INDEX_FILES:
            idx.setdefault(folder.lower(), doc_id)
    return idx


def resolve_path(href: str, doc_id: str, id_prefix: str, idx: dict[str, str]) -> tuple[str | None, str]:
    parts = urlsplit(href)
    path = unquote(parts.path)
    if not path:  # "#anchor": same page
        return doc_id, "same_page"
    here = posixpath.dirname(doc_id[len(id_prefix) :])
    joined = path.lstrip("/") if path.startswith("/") else posixpath.join(here, path)
    norm = posixpath.normpath(joined) if joined else ""
    if norm.startswith(".."):
        return None, "unresolved"
    norm = "" if norm == "." else norm
    key = (norm[:-3] if norm.lower().endswith(".md") else norm).rstrip("/").lower()
    target = idx.get(key)
    return (target, "path") if target else (None, "unresolved")


def build(site: SiteData) -> Dialect:
    prefix = site.spec.id_prefix
    idx = path_index(sorted(site.front_matter), prefix)

    def render(text: str, stats: Counter[str] | None) -> str:
        return text

    def kind_href(href: str) -> tuple[str, str, str]:
        kind = classify_href(href)
        # "/x.md" is a path from the docs root in a plain repository, not another site
        return ("relative" if kind == "site_path_other" else kind), href, href

    def extract_links(raw: str, refs: dict[str, Any]) -> list[Link]:
        return markdown_and_html_links(raw, refs, kind_href)

    def resolve(kind: str, href: str, doc_id: str) -> tuple[str | None, str]:
        if kind in ("relative", "same_page_anchor"):
            return resolve_path(href, doc_id, prefix, idx)
        return None, "external"

    return Dialect(
        name="commonmark",
        render=render,
        tag_only=lambda raw: False,
        only_closers=lambda raw: False,
        extract_links=extract_links,
        resolve=resolve,
        anchor_of=default_anchor_of,
    )

"""Plain CommonMark repositories (the default when a dataset has no dataset.yaml).

Text is used as written (no markup is rendered away). Every link is resolved by the shared rules of links.py
(file paths, site paths with a learned prefix, front matter aliases, page ids, wikilinks; decision 118).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from depgraph.shared.ingest.dialects import Dialect, Link, SiteData
from depgraph.shared.ingest.markdown import classify_href, default_anchor_of, markdown_and_html_links


def build(site: SiteData) -> Dialect:
    def render(text: str, stats: Counter[str] | None) -> str:
        return text

    def kind_href(href: str) -> tuple[str, str, str]:
        kind = classify_href(href)
        # "/x.md" is a path from the docs root in a plain repository, not another site
        return ("relative" if kind == "site_path_other" else kind), href, href

    def extract_links(raw: str, refs: dict[str, Any]) -> list[Link]:
        return markdown_and_html_links(raw, refs, kind_href)

    return Dialect(
        name="commonmark",
        render=render,
        tag_only=lambda raw: False,
        only_closers=lambda raw: False,
        extract_links=extract_links,
        resolve=lambda kind, href, doc_id: (None, "unresolved"),  # build_dialect hands every link to links.py
        anchor_of=default_anchor_of,
    )

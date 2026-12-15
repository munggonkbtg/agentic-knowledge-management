"""Shared link rules (links.py, decision 118): one row per case of the catalogue, then whole datasets of each kind
of source (docs site, Obsidian vault, Notion export) read with no dataset.yaml."""

from __future__ import annotations

import random
import unicodedata
from pathlib import Path

import pytest

from depgraph.shared.ingest import build_corpus
from depgraph.shared.ingest.dataset import open_source
from depgraph.shared.ingest.links import LinkResolver, extract_wikilinks, match_anchor, mkdocs_slug

HEX = "0123456789abcdef0123456789abcdef"
NFD_CAFE = unicodedata.normalize("NFD", "notes/café.md")  # macOS stores file names decomposed
FM = {
    "README.md": {},
    "guide/README.md": {},
    "guide/setup.md": {"title": "Setup Guide"},
    "guide/deploy.md": {"aliases": ["/old/deploy/"], "slug": "ship"},
    "concepts/pods.md": {},
    "a/b.md": {},
    "a/x.md": {},
    "a/b/x.md": {},
    "a/y.md": {},
    "v1/install.md": {},
    "v2/install.md": {},
    "Case/File.md": {},
    "case/file.md": {},
    NFD_CAFE: {},
    f"Notes/Meeting Notes {HEX}.md": {},
    "wiki/page.md": {"page_id": 98765},
}


@pytest.fixture
def r() -> LinkResolver:
    return LinkResolver(FM, site_hosts=["corp.atlassian.net"])


@pytest.mark.parametrize(
    ("source", "kind", "href", "want"),
    [
        # 4 file path forms: .md, no extension, .html, query string
        ("guide/deploy.md", "relative", "setup.md#install", ("guide/setup.md", "path")),
        ("guide/deploy.md", "relative", "setup", ("guide/setup.md", "path")),
        ("guide/deploy.md", "relative", "setup.html", ("guide/setup.md", "path")),
        ("guide/deploy.md", "relative", "setup.md?tab=1", ("guide/setup.md", "path")),
        ("guide/deploy.md", "relative", "../concepts/pods/", ("concepts/pods.md", "path")),
        # 5 index files stand for their folder
        ("concepts/pods.md", "relative", "/guide/", ("guide/README.md", "path")),
        ("concepts/pods.md", "relative", "/", ("README.md", "path")),
        ("README.md", "relative", "/guide/index.html", ("guide/README.md", "path")),  # generated-site index form
        # 3 pretty URLs: from page /a/b/, ../y/ is /a/y/; both readings naming different pages is ambiguous
        ("a/b.md", "relative", "../y/", ("a/y.md", "page_relative")),
        ("a/b.md", "relative", "x", (None, "ambiguous")),
        ("a/b.md", "relative", "x.md", ("a/x.md", "path")),  # `.md` names a file: never page-relative
        ("guide/deploy.md", "relative", "../README.md", ("README.md", "path")),  # not guide/README.md
        # 6 escapes, Unicode forms, Windows separators
        ("README.md", "relative", "notes/caf%C3%A9.md", (NFD_CAFE, "path")),
        ("Notes/a.md", "relative", f"Meeting%20Notes%20{HEX}.md", (f"Notes/Meeting Notes {HEX}.md", "path")),
        ("guide/deploy.md", "relative", "..\\README.md", ("README.md", "path")),
        # 7 case: exact first, folded only when one page has the name
        ("guide/deploy.md", "relative", "SETUP.md", ("guide/setup.md", "casefold")),
        ("README.md", "relative", "/Case/File.md", ("Case/File.md", "path")),
        ("README.md", "relative", "/CASE/FILE.md", (None, "ambiguous")),
        # 8 above the docs root
        ("README.md", "relative", "../outside.md", (None, "outside_root")),
        # 9 files that are not pages
        ("README.md", "relative", "img/diagram.png", (None, "asset")),
        ("README.md", "relative", "/docs/v1.2", (None, "unresolved")),
        # 10 front matter names: aliases (site paths) and slug (in the page's folder)
        ("README.md", "relative", "/old/deploy/", ("guide/deploy.md", "alias")),
        ("README.md", "relative", "/guide/ship/", ("guide/deploy.md", "alias")),
        # 11 a shared tail is never enough: no suffix guessing
        ("README.md", "relative", "/latest/install/", (None, "unresolved")),
        # 13 page ids: 32-hex on any host, numbers only on the dataset's own hosts
        (
            "README.md",
            "external",
            f"https://www.notion.so/Meeting-Notes-{HEX}",
            (f"Notes/Meeting Notes {HEX}.md", "page_id"),
        ),
        (
            "README.md",
            "external",
            "https://corp.atlassian.net/wiki/spaces/K/pages/98765/Page",
            ("wiki/page.md", "page_id"),
        ),
        ("README.md", "external", "https://other.example/pages/98765/", (None, "external")),
        ("guide/setup.md", "external", "https://corp.atlassian.net", ("README.md", "path")),  # bare host = site root
        # same page, empty and other schemes
        ("guide/setup.md", "same_page_anchor", "#install", ("guide/setup.md", "same_page")),
        ("README.md", "empty", "", (None, "external")),
        ("README.md", "scheme_mailto", "mailto:a@example.com", (None, "external")),
        # 15 wikilinks: path, file name, title; two pages with the name are ambiguous
        ("README.md", "wikilink", "guide/setup", ("guide/setup.md", "wikilink")),
        ("README.md", "wikilink", "pods", ("concepts/pods.md", "wikilink")),
        ("README.md", "wikilink", "Setup Guide#Install", ("guide/setup.md", "wikilink")),
        ("README.md", "wikilink", "install", (None, "ambiguous")),
        ("README.md", "wikilink", "Missing page", (None, "unresolved")),
        ("guide/setup.md", "wikilink", "#Install", ("guide/setup.md", "same_page")),
    ],
)
def test_resolve(r, source, kind, href, want):
    assert r.resolve(kind, href, source) == want


def test_a_bare_site_url_is_never_the_page_itself():
    r = LinkResolver({"a.md": {}}, site_hosts=["site.io"])  # no root page
    assert r.resolve("external", "https://site.io", "a.md") == (None, "unresolved")


def test_site_prefix_is_learned_from_enough_distinct_links():
    r = LinkResolver(FM)
    hrefs = ["/docs/guide/setup/", "/docs/concepts/pods/#x", "/docs/guide/deploy/", "/docs/guide/setup/"]
    assert r.learn(hrefs) == {"base_path:docs": 3}
    assert r.resolve("relative", "/docs/guide/setup/#install", "README.md") == ("guide/setup.md", "base_path")
    assert r.resolve("relative", "/docs/no/such/page/", "README.md") == (None, "unresolved")


def test_a_partial_copy_of_a_site_learns_its_prefix():
    """Most links of a few copied pages point to pages left behind; they must not outvote the ones that match."""
    r = LinkResolver(FM)
    missing = [f"/docs/elsewhere/page-{i}/" for i in range(40)]
    assert r.learn(missing + ["/docs/guide/setup/", "/docs/concepts/pods/", "/docs/guide/deploy/"]) == {
        "base_path:docs": 3
    }


def test_two_links_do_not_teach_a_prefix():
    r = LinkResolver(FM)
    assert r.learn(["/docs/guide/setup/", "/docs/concepts/pods/", "/docs/guide/setup/"]) == {}
    assert r.resolve("relative", "/docs/guide/setup/", "README.md") == (None, "unresolved")


def test_own_host_is_learned_and_other_hosts_are_not():
    r = LinkResolver(FM)
    own = [
        "https://site.io/docs/guide/setup/",
        "https://site.io/docs/concepts/pods/",
        "https://site.io/docs/guide/deploy/",
    ]
    other = ["https://github.com/org/repo/blob/main/x.go", "https://github.com/org/repo/issues/1"]
    assert r.learn(own + other) == {"site_host:site.io": 3, "base_path:docs": 3}
    assert r.resolve("external", "https://site.io/docs/guide/setup/", "README.md") == ("guide/setup.md", "base_path")
    assert r.resolve("external", "https://github.com/org/repo/blob/main/x.go", "README.md") == (None, "external")


def test_fixed_rules_need_no_learning():
    r = LinkResolver(FM, base_paths=["/en/latest/"], learn_base_paths=False)
    assert r.learn(["/x/guide/setup/"] * 5) == {}
    assert r.resolve("relative", "/en/latest/guide/setup.html", "README.md") == ("guide/setup.md", "base_path")


def test_learning_does_not_depend_on_link_order():
    hrefs = [f"/docs/{p}/" for p in ("guide/setup", "concepts/pods", "guide/deploy", "a/x", "a/y")] + ["/blog/a/x/"] * 3
    results = set()
    for seed in range(5):
        random.Random(seed).shuffle(hrefs)
        results.add(tuple(LinkResolver(FM).learn(hrefs).items()))
    assert len(results) == 1


def test_wikilinks_outside_code_only():
    raw = "See [[guide/setup#Install|the setup]] and [[pods]].\n\n```\n[[in code]]\n```\n\n`[[span]]` ![[image.png]]\n"
    got = [(x["href"], x["anchor_text"]) for x in extract_wikilinks(raw)]
    assert got == [("guide/setup#Install", "the setup"), ("pods", "pods")]


def test_anchor_names():
    exact = {"install": "s#install"}
    other = {"install-steps": {"s#install"}, "intro_1": {"s#intro~2"}, "a heading": {"s#a"}, "dup": {"s#1", "s#2"}}
    assert match_anchor("Install", exact, other) == "s#install"
    assert match_anchor("install-steps", exact, other) == "s#install"  # heading-text slug, custom {#install} id
    assert match_anchor("intro_1", exact, other) == "s#intro~2"  # MkDocs numbers a repeated heading _1
    assert match_anchor("A%20Heading".replace("%20", " "), exact, other) == "s#a"  # [[Page#A Heading]]
    assert match_anchor("dup", exact, other) is None  # two sections: no guess
    assert mkdocs_slug("Café: the Setup!") == "cafe-the-setup"


# ---------------------------------------------------------------- whole datasets, no dataset.yaml


def _dataset(tmp_path: Path, pages: dict[str, str]) -> Path:
    for rel, text in pages.items():
        p = tmp_path / "docs" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


def _refs(root: Path) -> tuple[set[tuple[str, str]], dict, list]:
    """REFERENCES as (source document, target unit), the link counters and the unresolved links."""
    docs, units, edges, det = build_corpus(open_source(root))
    refs = {(e["source"].split("#")[0], e["target"]) for e in edges if e["edge_type"] == "REFERENCES"}
    return refs, det["link_stats"], det["unresolved"]


def test_docs_site_export(tmp_path):
    """Hugo/Docusaurus-style pages: /docs/ site paths, .html, own-host URLs, a heading's text slug, an alias."""
    root = _dataset(
        tmp_path,
        {
            "guide/setup.md": "# Setup\n\n## Install steps {#install}\n\nRun it.\n",
            "concepts/pods.md": "---\naliases: [/old/pods/]\n---\n# Pods\n\nSee [setup](/docs/guide/setup/).\n",
            "guide/deploy.md": (
                "# Deploy\n\nFirst [install](/docs/guide/setup/#install-steps), "
                "learn [pods](/docs/concepts/pods.html).\n\n"
                "Also [a](https://docs.example.com/docs/guide/setup/), "
                "[b](https://docs.example.com/docs/concepts/pods/), "
                "[c](https://docs.example.com/docs/guide/deploy/), [old](/old/pods/), [blog](/blog/2020/x/).\n"
            ),
        },
    )
    refs, stats, unresolved = _refs(root)
    assert ("guide/deploy.md", "guide/setup.md#setup/install-steps") in refs  # heading text slug, custom id set
    assert ("guide/deploy.md", "concepts/pods.md") in refs
    assert ("concepts/pods.md", "guide/setup.md") in refs
    assert stats["learned_base_path:docs"] >= 3 and stats["learned_site_host:docs.example.com"] == 3
    assert [u["href"] for u in unresolved] == ["/blog/2020/x/"]


def test_obsidian_vault(tmp_path):
    root = _dataset(
        tmp_path,
        {
            "Setup Guide.md": "# Setup Guide\n\n## Install Steps\n\nRun it.\n",
            "daily/2024-01-01.md": (
                "# Today\n\nRead [[Setup Guide#Install Steps|the steps]].\n\n```\n[[not a link]]\n```\n"
            ),
        },
    )
    refs, _, unresolved = _refs(root)
    assert refs == {("daily/2024-01-01.md", "Setup Guide.md#setup-guide/install-steps")}
    assert unresolved == []


def test_notion_export(tmp_path):
    root = _dataset(
        tmp_path,
        {
            f"Team/Meeting Notes {HEX}.md": "# Meeting Notes\n\nNotes.\n",
            "Team/Index.md": (
                f"# Index\n\n[notes](Meeting%20Notes%20{HEX}.md) and "
                f"[online](https://www.notion.so/team/Meeting-Notes-{HEX}?pvs=4).\n"
            ),
        },
    )
    refs, stats, _ = _refs(root)
    assert refs == {("Team/Index.md", f"Team/Meeting Notes {HEX}.md")}
    assert stats["method:page_id"] == 1 and stats["method:path"] == 1


def test_an_html_id_in_a_code_example_is_not_an_anchor(tmp_path):
    root = _dataset(
        tmp_path,
        {
            "page.md": (
                '# Page\n\n## Example\n\n```html\n<div id="install"></div>\n```\n\n'
                "## Install {#setup}\n\nRun it.\n\n## Links\n\nGo to [install](#install).\n"
            ),
        },
    )
    refs, _, _ = _refs(root)
    assert ("page.md", "page.md#page/install") in refs  # the heading, not the code example's section

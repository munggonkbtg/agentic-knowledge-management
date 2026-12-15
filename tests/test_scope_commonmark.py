"""Scope globs and the CommonMark dialect's path links."""

from __future__ import annotations

from depgraph.shared.ingest.dataset import DatasetSpec, ScopeRules, glob_regex, scope_reason
from depgraph.shared.ingest.dialects import SiteData, build_dialect
from depgraph.shared.ingest.links import LinkResolver


def test_glob():
    assert glob_regex("**/*.md").match("a.md") and glob_regex("**/*.md").match("x/y/a.md")
    assert not glob_regex("*.md").match("x/a.md")
    assert glob_regex("reference/glossary/**").match("reference/glossary/pod.md")
    assert not glob_regex("test.md").match("x/test.md")
    assert not glob_regex("**/*.md").match("a.mdx")


def test_scope_reason_order():
    rules = ScopeRules(exclude=["gen/**"], exclude_front_matter_true=["draft"], exclude_readme=True)
    assert scope_reason("a.md", {}, rules) is None
    assert scope_reason("a.png", {}, rules) == "not_included"
    assert scope_reason("gen/a.md", {}, rules) == "excluded:gen/**"
    assert scope_reason("a.md", {"draft": True}, rules) == "front_matter:draft"
    assert scope_reason("a.md", {"draft": "yes"}, rules) is None  # only a real `true` counts
    assert scope_reason("x/README.md", {}, rules) == "readme"


def test_commonmark_paths():
    ids = ["p/README.md", "p/guide/setup.md", "p/guide/deploy.md"]
    r = LinkResolver({d: {} for d in ids}, "p/")
    here = "p/guide/deploy.md"
    assert r.resolve("relative", "setup.md#install", here) == ("p/guide/setup.md", "path")
    assert r.resolve("relative", "../README.md", here) == ("p/README.md", "path")
    assert r.resolve("relative", "/guide/", here) == (None, "unresolved")
    assert r.resolve("relative", "/", here) == ("p/README.md", "path")
    assert r.resolve("same_page_anchor", "#x", here) == (here, "same_page")
    assert r.resolve("relative", "../../out.md", here) == (None, "outside_root")


def test_commonmark_dialect_keeps_text_and_skips_external():
    d = build_dialect(SiteData(DatasetSpec(name="c"), {"a.md": {}, "b.md": {}}, {}))
    assert d.render("{{< note >}} x", None) == "{{< note >}} x"
    links = d.extract_links("[b](b.md) [w](https://w.org) [r](/b.md)", {})
    assert [d.resolve(ln["kind"], ln["href"], "a.md") for ln in links] == [
        ("b.md", "path"),
        (None, "external"),
        ("b.md", "path"),
    ]

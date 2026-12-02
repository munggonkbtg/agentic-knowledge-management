"""Scope globs and the CommonMark dialect's path links."""

from __future__ import annotations

from depgraph.core.dataset_spec import DatasetSpec, ScopeRules
from depgraph.core.dialects import SiteData, build_dialect
from depgraph.core.dialects.commonmark import path_index, resolve_path
from depgraph.core.scope import glob_regex, scope_reason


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
    idx = path_index(ids, "p/")
    here = "p/guide/deploy.md"
    assert resolve_path("setup.md#install", here, "p/", idx) == ("p/guide/setup.md", "path")
    assert resolve_path("../README.md", here, "p/", idx) == ("p/README.md", "path")
    assert resolve_path("/guide/", here, "p/", idx) == (None, "unresolved")
    assert resolve_path("/", here, "p/", idx) == ("p/README.md", "path")
    assert resolve_path("#x", here, "p/", idx) == (here, "same_page")
    assert resolve_path("../../out.md", here, "p/", idx) == (None, "unresolved")


def test_commonmark_dialect_keeps_text_and_skips_external():
    d = build_dialect(SiteData(DatasetSpec(name="c"), {"a.md": {}, "b.md": {}}, {}))
    assert d.render("{{< note >}} x", None) == "{{< note >}} x"
    links = d.extract_links("[b](b.md) [w](https://w.org) [r](/b.md)", {})
    assert [d.resolve(ln["kind"], ln["href"], "a.md") for ln in links] == [
        ("b.md", "path"),
        (None, "external"),
        ("b.md", "path"),
    ]

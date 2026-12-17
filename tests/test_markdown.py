"""Parsing and link extraction (ported from kms-dataset tests/test_parse_graph.py and test_mdtext.py)."""

from __future__ import annotations

import pytest

from depgraph.shared.ingest import hugo as hd
from depgraph.shared.ingest.dataset import DatasetSpec, HugoOptions
from depgraph.shared.ingest.dialects import SiteData, build_dialect
from depgraph.shared.ingest.markdown import (
    build_edges,
    classify_href,
    corpus_edge_id,
    parse_document,
    reference_defs,
    split_front_matter,
)

I18N_TOML = '[note]\nother = "Note:"\n\n[whatsnext_heading]\nother = "What\'s next"\n'
OPTS = HugoOptions(
    site_hosts=["kubernetes.io", "www.kubernetes.io"],
    glossary_dir="content/en/docs/reference/glossary/",
    api_reference_prefix="/docs/reference/kubernetes-api/",
)
SPEC = DatasetSpec(name="t", dialect="hugo", id_prefix="content/en/docs/", hugo=OPTS)

DOC = """---
title: Pods
weight: 10
---

<!-- overview -->

Intro with {{< glossary_tooltip text="containers" term_id="container" >}}.

## Using Pods {#use}

{{< note >}}
Run a [runtime](/docs/setup/cri/) first.
{{< /note >}}

```yaml
# not a heading
kind: Pod
```

### Details

{{< codenew file="pods/simple-pod.yaml" >}}

## {{% heading "whatsnext" %}}

* [Lifecycle](/docs/concepts/pod-lifecycle/)
"""


def dialect(front_matter=None):
    return build_dialect(SiteData(SPEC, front_matter or {}, {"i18n/en.toml": I18N_TOML}))


def _parse():
    return parse_document("content/en/docs/pods.md", DOC, "sha0", dialect())


def test_split_front_matter():
    fm, body, err = split_front_matter("---\ntitle: Pods\nweight: 10\n---\n\n# Hi\n")
    assert err is None and fm == {"title": "Pods", "weight": 10} and body.strip() == "# Hi"
    assert split_front_matter("# no fm")[2] == "no_front_matter"
    assert split_front_matter("+++\ntitle = 'x'\n+++\n")[2] == "toml_front_matter"


def test_sections_reconstruct_body_and_ids():
    doc, units = _parse()
    body = DOC.split("---\n", 2)[2]
    secs = [u for u in units if u["unit_type"] == "section"]
    assert "".join(s["raw_text"] for s in secs) == body
    assert [s["unit_id"].split("#", 1)[1] for s in secs] == ["_intro", "using-pods", "using-pods/details", "whats-next"]
    assert secs[1]["anchor"] == "use" and secs[3]["heading_path"] == ["Pods", "What's next"]
    assert secs[2]["parent_id"] == secs[1]["unit_id"]
    assert doc["n_units"] == len(units) and len({u["unit_id"] for u in units}) == len(units)
    assert doc["snapshot_sha"] == "sha0" and doc["front_matter"] == {"title": "Pods", "weight": 10}


def test_shortcode_handling_and_note_merge():
    _, units = _parse()
    by_id = {u["unit_id"].split("#", 1)[1] if "#" in u["unit_id"] else "doc": u for u in units}
    assert by_id["_intro#p1"]["text"] == "Intro with containers."
    # the note opener is merged into the block it wraps, the closer is dropped from the text
    assert by_id["using-pods#p1"]["text"] == "Note:\nRun a [runtime](/docs/setup/cri/) first."
    assert by_id["using-pods#c2"]["unit_type"] == "code_block"
    assert by_id["using-pods/details#p1"]["text"] == '[[codenew file="pods/simple-pod.yaml"]]'
    assert all(u["text"] for u in units)


def test_duplicate_headings_get_suffixes():
    _, units = parse_document("d.md", "# A\n\nx\n\n# A\n\ny\n", None, dialect())
    secs = [u for u in units if u["unit_type"] == "section"]
    assert [s["unit_id"] for s in secs] == ["d.md#a", "d.md#a~2"]
    assert [s["anchor"] for s in secs] == ["a", "a-1"]


def test_escaped_shortcode_kept_literally():
    assert hd.render_shortcodes("{{</* note */>}}", {}, OPTS) == "{{< note >}}"


def test_shortcodes():
    scs = hd.find_shortcodes('{{< glossary_tooltip text="Pods" term_id="pod" >}} {{< note >}}x{{< /note >}}')
    assert [s.name for s in scs] == ["glossary_tooltip", "note", "note"]
    assert scs[0].params["term_id"] == "pod" and scs[2].closing


def test_extract_links_ref_in_destination_and_reference_style():
    raw = 'See [ObjectMeta]({{< ref "../definitions/meta#ObjectMeta" >}}) and [svc][s].\n'
    links = hd.extract_links(raw, reference_defs(raw + "\n[s]: /docs/concepts/service/\n"), OPTS)
    kinds = [(ln["kind"], ln["href"]) for ln in links]
    assert ("shortcode_ref", "../definitions/meta#ObjectMeta") in kinds
    assert ("site_path_docs", "/docs/concepts/service/") in kinds


def test_doc_url_classify_resolve():
    root = "content/en/"
    assert hd.doc_url("content/en/docs/concepts/workloads/pods/_index.md", root) == "/docs/concepts/workloads/pods/"
    assert hd.doc_url("content/en/docs/concepts/overview/components.md", root) == "/docs/concepts/overview/components/"
    hosts = ("kubernetes.io",)
    assert classify_href("https://kubernetes.io/docs/x/", "/docs/", hosts) == "absolute_url_to_docs"
    assert classify_href("https://kubernetes.io/docs/x/") == "external"  # no site configured
    assert classify_href("/docs/x", "/docs/") == "site_path_docs"
    assert hd.resolve_href("../b/#sec", "/docs/a/page/", OPTS) == ("/docs/a/b/", "sec")


def _resolver():
    idx = {
        "/docs/a/page/": "content/en/docs/a/page.md",
        "/docs/ref/definitions/meta/": "content/en/docs/ref/definitions/meta.md",
        "/docs/ref/new/lease/": "content/en/docs/ref/new/lease.md",
    }
    redirects = ({"/docs/ref/old/lease/": "/docs/ref/new/lease/"}, [])
    return hd.Resolver(idx, redirects, {"pod": "content/en/docs/reference/glossary/pod.md"}, OPTS)


def test_resolver_ref_relative_to_file_dir():
    r = _resolver()
    assert r.resolve("shortcode_ref", "../definitions/meta#X", "content/en/docs/ref/core/pod.md") == (
        "content/en/docs/ref/definitions/meta.md",
        "url_index",
    )


def test_resolver_redirect_glossary_unresolved_external():
    r = _resolver()
    page = "content/en/docs/a/page.md"
    assert r.resolve("site_path_docs", "/docs/ref/old/lease/", page)[1] == "redirect"
    assert r.resolve("shortcode_glossary_tooltip", "Pod", page)[1] == "glossary"
    assert r.resolve("site_path_docs", "/docs/nowhere/", page)[1] == "unresolved"
    assert r.resolve("external", "https://etcd.io/", page)[1] == "external"


def test_url_index_aliases_and_redirect_rules():
    a = "content/en/docs/a.md"
    idx = hd.build_url_index({a: {"aliases": ["/docs/old-a/"], "slug": "alpha"}}, "content/en/")
    assert idx == {"/docs/a/": a, "/docs/old-a/": a, "/docs/alpha/": a}
    exact, splat = hd.parse_redirects("# comment\n/docs/x/ /docs/y/ 301\n/docs/old/* /docs/new/:splat\n")
    assert exact == {"/docs/x/": "/docs/y/"} and splat == [("/docs/old/", "/docs/new/")]


A_ID, B_ID = "content/en/docs/a.md", "content/en/docs/b.md"


def _link(a: str, b: str) -> tuple[list[dict], list[dict], list[dict], dict]:
    """Parse pages a and b (as A_ID, B_ID) and build their edges: (edges, REFERENCES edges, unresolved, stats)."""
    d = dialect({A_ID: {"title": "A"}, B_ID: {"title": "B"}})
    units = parse_document(A_ID, a, None, d)[1] + parse_document(B_ID, b, None, d)[1]
    edges, unresolved, stats = build_edges({A_ID: a, B_ID: b}, units, d)
    return edges, [e for e in edges if e["edge_type"] == "REFERENCES"], unresolved, stats


def test_build_edges_contains_references_anchor():
    a = "---\ntitle: A\n---\n\nSee [b](/docs/b/#two) and [ext](https://x.org/).\n"
    b = "---\ntitle: B\n---\n\n## Two\n\ntext\n"
    edges, refs, unresolved, stats = _link(a, b)
    assert [(e["source"], e["target"]) for e in refs] == [(A_ID + "#_intro#p1", B_ID + "#two")]
    assert refs[0]["edge_id"] == corpus_edge_id(refs[0]["source"], refs[0]["target"], "REFERENCES")
    assert refs[0]["evidence"]["anchor_resolved"] is True and refs[0]["cross_document"] is True
    assert stats["method:external"] == 1 and not unresolved
    assert {e["edge_type"] for e in edges} == {"CONTAINS", "REFERENCES"}


def test_anchors_with_thai_marks_and_percent_encoded_links_resolve():
    a = "---\ntitle: A\n---\n\nSee [b](/docs/b/#การติดตั้ง) and [c](/docs/b/#café).\n"
    b = "---\ntitle: B\n---\n\n## การติดตั้ง\n\ntext\n\n## Café\n\ntext\n"
    _, refs, unresolved, _ = _link(a, b)
    assert len(refs) == 2 and all(e["evidence"]["anchor_resolved"] for e in refs), refs
    assert not unresolved


def test_link_in_heading_keeps_its_anchor_and_html_links_in_code_are_not_edges():
    a = (
        "---\ntitle: A\n---\n\nSee [b](/docs/b/#install-helm).\n\n"
        '```html\n<a href="/docs/b/">old</a>\n```\n\nInline `<a href="/docs/b/">x</a>` too.\n'
    )
    b = "---\ntitle: B\n---\n\n## Install [Helm](https://helm.sh)\n\ntext\n"
    _, refs, unresolved, _ = _link(a, b)
    assert len(refs) == 1 and refs[0]["evidence"]["anchor_resolved"] is True, refs
    assert not unresolved


def test_a_stray_backtick_does_not_hide_a_link_and_reference_links_in_headings_keep_the_anchor():
    from depgraph.shared.ingest.markdown import MD_LINK_RE, heading_anchor, markdown_and_html_links

    src = 'Press the ` key.\n\nSee <a href="b.md">B</a>.\n\nRun `ls` now.\n'
    assert [ln["href"] for ln in markdown_and_html_links(src, {}, lambda h: ("relative", h, h))] == ["b.md"]
    assert heading_anchor(MD_LINK_RE.sub(r"\1", "Install [Helm][helm]")) == "install-helm"


@pytest.mark.parametrize(
    ("body", "want"),
    [
        ("A\n\n{{< comment >}}\nTODO: x\n\n- hidden\n\n{{< /comment >}}\n\nMore.", ["A", "More."]),
        ("A\n\n{{< comment >}}\nTODO: x\n\n- hidden\n\n{{< /comment >}}", ["A"]),
        ("A {{< comment >}}x\n\n- hidden\n\n{{< /comment >}} tail\n\n- shown", ["A tail", "- shown"]),
        ('A [x](/docs/{{< param "v"\n>}}/#a) b.\n\nMore.', ['A [x](/docs/[[param "v"]]/#a) b.', "More."]),
        # an unclosed tag runs into the next one and rendering drops the text between: the blocks keep it, so G1 stops
        ('A {{< param "x"\n\nKept.\n\nB {{< param "y" >}}.', ['A {{< param "x"', "Kept.", 'B [[param "y"]].']),
        ("{{< comment >}}\nA\n\nKept.\n\n{{< comment >}}\nx\n{{< /comment >}}", ["[[comment]]\nA", "Kept."]),
    ],
)
def test_no_block_begins_inside_a_hugo_comment_or_tag(body, want):
    """NEW-01 (decision 119): such a block kept the tag or hidden text that its section's text does not have."""
    _, units = parse_document("d.md", f"## S\n\n{body}\n", None, dialect())
    assert [u["text"] for u in units if u["unit_type"] not in ("document", "section")] == want


@pytest.mark.parametrize("char", ["\u2028", "\x0c", "\x85"])
def test_a_character_only_python_calls_a_line_break_moves_no_text(char: str):
    """Decision 126: str.splitlines counted one more line than markdown-it, so later sections held the wrong text."""
    doc = f"# Top\n\nOne{char}two{char}three.\n\n## Install\n\nRun it.\n\n## Remove\n\nDelete it.\n"
    _, units = parse_document("a.md", doc, None, dialect())
    texts = {u["heading_path"][-1]: u["text"] for u in units if u["unit_type"] == "section"}
    assert texts["Install"] == "## Install\n\nRun it." and texts["Remove"] == "## Remove\n\nDelete it."

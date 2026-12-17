"""Unit tests for g1_structural masking: same removal rule as kms-dataset's graph._remove_link / apply_masks."""

from __future__ import annotations

import pytest

from depgraph.shared.masking import ancestors, mask_href, masked_texts, remove_link


@pytest.mark.parametrize(
    ("text", "expected", "n"),
    [
        ("see [the page](/docs/x/) now", "see the page now", 1),
        ('see [the page](/docs/x/ "title") now', "see the page now", 1),
        ("[a [nested] b](/docs/x/)", "a [nested] b", 1),
        ('<a href="/docs/x/">html</a> and [md](/docs/x/)', "html and md", 2),
        ("[other](/docs/xy/) and [x](/docs/x/#a)", "[other](/docs/xy/) and [x](/docs/x/#a)", 0),
    ],
)
def test_remove_link(text, expected, n):
    assert remove_link(text, "/docs/x/") == (expected, n)


def test_mask_href_prefers_rendered():
    assert mask_href({"raw_link": '{{< ref "a.md" >}}', "rendered_href": "a.md"}) == "a.md"
    assert mask_href({"raw_link": "/docs/a/"}) == "/docs/a/"


def test_masked_texts_source_and_ancestors_only():
    units = {
        "d": {"text": "[l](/x/) [l](/y/)", "parent_id": None},
        "s": {"text": "[l](/x/)", "parent_id": "d"},
        "b": {"text": "[l](/x/)", "parent_id": "s"},
        "other": {"text": "[l](/x/)", "parent_id": "d"},
    }
    texts, c = masked_texts(units, [{"edge_id": "e", "source_unit_id": "b", "raw_link": "/x/"}])
    assert texts == {"b": "l", "s": "l", "d": "l [l](/y/)"}
    assert c == {"masks_applied": 1, "masks_source_not_found": 0, "masks_link_not_found": 0}
    assert ancestors(units, "b") == ["s", "d"]


def test_masked_texts_counts_missing():
    units = {"a": {"text": "no links", "parent_id": None}}
    masks = [
        {"edge_id": "1", "source_unit_id": "a", "raw_link": "/x/"},
        {"edge_id": "2", "source_unit_id": "gone", "raw_link": "/x/"},
    ]
    texts, c = masked_texts(units, masks)
    assert texts == {}
    assert c == {"masks_applied": 0, "masks_source_not_found": 1, "masks_link_not_found": 1}

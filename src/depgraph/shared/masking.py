"""Hide the RQ1 masked links in unit text (decision 51).

kms-dataset keeps every masked link in `units.jsonl`; only `link_masks.jsonl` says which ones are hidden. Removing
the REFERENCES edge is not enough: the link's URL is still in the text of its block, section and document, and that
text is embedded (G2), sent to the LLM (G3/G4) and loaded into Neo4j (G5). kms-dataset's `graph.apply_masks` says
experiments must build their graph from the masked view; this module does the same, with the same rule
(`graph._remove_link`): the markdown or HTML link is replaced by its anchor text.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def remove_link(text: str, href: str) -> tuple[str, int]:
    """Replace every markdown `[anchor](href "title")` and HTML `<a href="href">anchor</a>` link to `href` with its
    anchor text. Returns the new text and how many links were removed."""
    h = re.escape(href)
    n = 0

    def anchor(m: re.Match[str]) -> str:
        nonlocal n
        n += 1
        return m.group(1)

    text = re.sub(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*" + h + r"(?:\s+\"[^\"]*\")?\s*\)", anchor, text)
    text = re.sub(r"<a\s[^>]*?href\s*=\s*[\"']" + h + r"[\"'][^>]*>(.*?)</a>", anchor, text, flags=re.I | re.S)
    return text, n


def mask_href(mask: Mapping[str, Any]) -> str:
    """The href as it appears in unit text (`{{< ref "x" >}}` is rendered to `x`, so masks carry `rendered_href`)."""
    return str(mask.get("rendered_href") or mask["raw_link"])


def ancestors(units: Mapping[str, Mapping[str, Any]], unit_id: str) -> list[str]:
    out: list[str] = []
    cur = units[unit_id].get("parent_id")
    while cur is not None:
        if cur in out:
            raise ValueError(f"parent cycle at {cur}")
        out.append(cur)
        cur = units[cur].get("parent_id")
    return out


def masked_texts(
    units: Mapping[str, Mapping[str, Any]], masks: list[Mapping[str, Any]]
) -> tuple[dict[str, str], dict[str, int]]:
    """Text of every unit touched by a mask, with the masked links removed from the source unit and all its ancestors.

    Returns ({unit_id: masked text} for changed units only, counts). `masks_source_not_found` counts masks whose
    source unit is not in `units`; `masks_link_not_found` counts masks whose link was not found in the source
    unit's text (both should be 0 on kms-dataset v0.2)."""
    texts: dict[str, str] = {}
    c = {"masks_applied": 0, "masks_source_not_found": 0, "masks_link_not_found": 0}
    for m in sorted(masks, key=lambda m: str(m["edge_id"])):
        src = m["source_unit_id"]
        if src not in units:
            c["masks_source_not_found"] += 1
            continue
        href = mask_href(m)
        found_in_source = False
        for uid in [src, *ancestors(units, src)]:
            new, n = remove_link(texts.get(uid, units[uid]["text"]), href)
            if n:
                texts[uid] = new
                found_in_source = found_in_source or uid == src
        c["masks_applied" if found_in_source else "masks_link_not_found"] += 1
    return texts, c


def masked_hrefs_by_section(
    units: Mapping[str, Mapping[str, Any]],
    masks: Sequence[Mapping[str, Any]],
    key: Callable[[Mapping[str, Any]], str] | None = None,
) -> dict[str, set[str]]:
    """{ancestor unit_id: hrefs (or `key`) of masks under it}. `masked_texts` removes every copy of a masked href
    from the source's ancestors, so a sibling block that links the same URL loses that link in its Section's text."""
    out: dict[str, set[str]] = defaultdict(set)
    for m in masks:
        if m["source_unit_id"] in units:
            for a in ancestors(units, m["source_unit_id"]):
                out[a].add((key or mask_href)(m))
    return out

"""Links and rule-based edges (kms-dataset v0.2 Phase 4 `graph.build_edges`, unchanged in behaviour).

CONTAINS: parent unit -> child unit. REFERENCES: from the block (or a section's heading part) that holds the link
to the target document, or to the target section when the link's #anchor matches one. Only targets inside the
corpus become edges; everything else is counted.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from depgraph.core.dialects import Dialect, Link
from depgraph.core.markdown.text import MD, reference_defs, split_front_matter

HTML_LINK_RE = re.compile(r"""<a\s[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)


def corpus_edge_id(source: str, target: str, etype: str) -> str:
    """Id of a corpus edge (kms-dataset's `graph.edge_id`; the graph stages use `schemas.edge_id`)."""
    return hashlib.sha256(f"{source}\x1f{target}\x1f{etype}".encode()).hexdigest()[:32]


def markdown_and_html_links(
    src: str, refs: dict[str, Any], kind_href: Callable[[str], tuple[str, str, str]]
) -> list[Link]:
    """Markdown links (incl. reference-style, defined anywhere in the document) and HTML <a> links in `src`.

    `kind_href(href)` returns (kind, href, raw_link) for the dialect."""
    out: list[Link] = []
    env = {"references": dict(refs)}
    for t in MD.parse(src, env):
        if t.type != "inline" or not t.children:
            continue
        ch = t.children
        for i, c in enumerate(ch):
            if c.type == "link_open":
                text = []
                for d in ch[i + 1 :]:
                    if d.type == "link_close":
                        break
                    text.append(d.content)
                href = c.attrGet("href")
                kind, href_s, raw_link = kind_href(str(href) if href else "")
                out.append(
                    {
                        "form": "markdown",
                        "kind": kind,
                        "href": href_s,
                        "anchor_text": "".join(text),
                        "raw_link": raw_link,
                    }
                )
    for m in HTML_LINK_RE.finditer(src):
        if "{{" in m.group(1):
            continue
        kind, href_s, raw_link = kind_href(m.group(1))
        out.append(
            {
                "form": "html",
                "kind": kind,
                "href": href_s,
                "anchor_text": re.sub(r"<[^>]+>", "", m.group(2)),
                "raw_link": raw_link,
            }
        )
    return out


def build_edges(
    texts: dict[str, str], units: list[dict[str, Any]], dialect: Dialect
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Counter[str]]:
    """(edges sorted by type/source/target, unresolved links, counters). `texts` = raw text of in-scope docs."""
    anchors: dict[str, dict[str, str]] = defaultdict(dict)  # doc_id -> anchor -> section unit_id
    by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for u in units:
        by_doc[u["doc_id"]].append(u)
        if u["unit_type"] == "section" and u.get("anchor"):
            anchors[u["doc_id"]].setdefault(u["anchor"].lower(), u["unit_id"])
    in_scope = set(by_doc)

    edges: dict[str, dict[str, Any]] = {}
    unresolved: list[dict[str, Any]] = []
    stats: Counter[str] = Counter()

    for u in units:  # CONTAINS: parent -> child
        if u.get("parent_id"):
            eid = corpus_edge_id(u["parent_id"], u["unit_id"], "CONTAINS")
            edges[eid] = {
                "edge_id": eid,
                "source": u["parent_id"],
                "target": u["unit_id"],
                "edge_type": "CONTAINS",
                "cross_document": False,
                "evidence": {},
            }

    for doc_id in sorted(by_doc):
        us = sorted(by_doc[doc_id], key=lambda x: x["order"])
        refs = reference_defs(split_front_matter(texts[doc_id])[1])
        # link holders: every block, plus each section's heading part (text before its first block)
        holders: list[tuple[dict[str, Any], str]] = []
        for s in (x for x in us if x["unit_type"] == "section"):
            blocks = [
                b for b in us if b.get("parent_id") == s["unit_id"] and b["unit_type"] not in ("section", "document")
            ]
            head = s["raw_text"]
            if blocks:
                head = head[: head.find(blocks[0]["raw_text"])]
            holders.append((s, head))
            holders.extend((b, b["raw_text"]) for b in blocks)
        for unit, raw in holders:
            for ln in dialect.extract_links(raw, refs):
                stats[f"form:{ln['form']}"] += 1
                target_doc, method = dialect.resolve(ln["kind"], ln["href"], doc_id)
                stats[f"method:{method}"] += 1
                if method in ("external", "static_generated"):
                    continue
                if target_doc is None:
                    unresolved.append(
                        {
                            "doc_id": doc_id,
                            "unit_id": unit["unit_id"],
                            "href": ln["href"],
                            "form": ln["form"],
                            "kind": ln["kind"],
                            "reason": "no_matching_file",
                        }
                    )
                    continue
                if target_doc not in in_scope:
                    stats["target_out_of_scope"] += 1
                    continue
                anchor = dialect.anchor_of(ln)
                target, anchor_ok = target_doc, None
                if anchor:
                    sec = anchors[target_doc].get(anchor.lower())
                    anchor_ok = sec is not None
                    if sec:
                        target = sec
                    stats["anchor_resolved" if anchor_ok else "anchor_unresolved"] += 1
                cross = target_doc != doc_id
                if not cross and target == doc_id:
                    stats["self_link_to_own_document"] += 1
                stats["edge_link_cross" if cross else "edge_link_same_doc"] += 1
                eid = corpus_edge_id(unit["unit_id"], target, "REFERENCES")
                if eid in edges:
                    edges[eid]["evidence"]["n_occurrences"] += 1
                    continue
                ev: dict[str, Any] = {
                    "anchor_text": ln["anchor_text"],
                    "raw_link": ln["raw_link"],
                    "link_form": ln["form"],
                    "link_kind": ln["kind"],
                    "resolution": method,
                    "n_occurrences": 1,
                }
                if anchor:
                    ev["anchor"] = anchor
                    ev["anchor_resolved"] = anchor_ok
                edges[eid] = {
                    "edge_id": eid,
                    "source": unit["unit_id"],
                    "target": target,
                    "edge_type": "REFERENCES",
                    "cross_document": cross,
                    "evidence": ev,
                }
    ordered = sorted(edges.values(), key=lambda e: (e["edge_type"], e["source"], e["target"]))
    return ordered, unresolved, stats


def default_anchor_of(ln: Link) -> str | None:
    href = ln["href"]
    return href.split("#", 1)[1] if "#" in href and href.split("#", 1)[1] else None

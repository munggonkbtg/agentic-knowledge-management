"""Split one markdown document into units: document > section > block (kms-dataset v0.2 Phase 3, unchanged).

Units at each level partition the text below them: the document's sections partition its body (front matter
removed) line by line, and the blocks of a section partition the section's lines after the heading. So
concatenating the raw_text of a document's sections, in order, gives back the body.

Ids: document = doc_id; section = `<doc_id>#<slug/of/heading/path>` (`_intro` for text before the first heading,
`~2`, `~3` for repeats); block = `<section_id>#<p|l|c|t><n>`.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from depgraph.core.dialects import Dialect
from depgraph.core.hashing import sha256_text
from depgraph.core.markdown.text import MD, clean, custom_heading_id, heading_anchor, slug, split_front_matter

BLOCK_TYPE = {
    "paragraph_open": "paragraph",
    "bullet_list_open": "list",
    "ordered_list_open": "list",
    "fence": "code_block",
    "code_block": "code_block",
    "table_open": "table",
    "html_block": "paragraph",
    "blockquote_open": "paragraph",
    "hr": "paragraph",
}
TYPE_LETTER = {"paragraph": "p", "list": "l", "code_block": "c", "table": "t"}

TokenCount = Callable[[str], int]


@dataclass
class _Block:
    start: int
    kind: str  # heading | paragraph | list | code_block | table
    level: int = 0
    heading_inline: str = ""


def _top_blocks(body: str) -> list[_Block]:
    out = []
    toks = MD.parse(body)
    for i, t in enumerate(toks):
        if t.level != 0 or t.map is None:
            continue
        if t.type == "heading_open":
            out.append(_Block(t.map[0], "heading", int(t.tag[1]), toks[i + 1].content))
        elif t.type in BLOCK_TYPE:
            out.append(_Block(t.map[0], BLOCK_TYPE[t.type]))
    return out


def _jsonable(x: Any) -> Any:
    return json.loads(json.dumps(x, default=str, sort_keys=True))


def _unit(
    uid: str,
    doc_id: str,
    utype: str,
    hpath: list[str],
    order: int,
    text: str,
    raw: str,
    count: TokenCount,
    parent: str | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    u: dict[str, Any] = {
        "unit_id": uid,
        "doc_id": doc_id,
        "unit_type": utype,
        "heading_path": hpath,
        "order": order,
        "text": text,
        "raw_text": raw,
        "content_hash": sha256_text(text),
        "n_tokens": count(text),
        "parent_id": parent,
    }
    if extra:
        u.update(extra)
    return u


def parse_document(
    doc_id: str,
    text: str,
    snapshot_sha: str | None,
    count: TokenCount,
    dialect: Dialect,
    stats: Counter[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(document record, units in order). `count` gives n_tokens; `stats` collects dialect counters."""

    def norm(raw: str, is_code: bool = False, st: Counter[str] | None = None) -> str:
        return clean(dialect.render(raw, st), is_code)

    fm, body, _err = split_front_matter(text)
    lines = body.splitlines(keepends=True)
    n = len(lines)
    title = norm(str(fm.get("title") or fm.get("linkTitle") or doc_id.rsplit("/", 1)[-1]))
    blocks = _top_blocks(body)

    def span(a: int, b: int) -> str:
        return "".join(lines[a:b])

    # ---- sections: preamble + one per heading: [start, end, level, heading text, custom id]
    heads = [b for b in blocks if b.kind == "heading"]
    sec_starts = [0] + [h.start for h in heads]
    sections: list[list[Any]] = []
    for k, s in enumerate(sec_starts):
        e = sec_starts[k + 1] if k + 1 < len(sec_starts) else n
        if k == 0:
            sections.append([s, e, 0, None, None])
        else:
            raw_h, custom = custom_heading_id(heads[k - 1].heading_inline)
            sections.append([s, e, heads[k - 1].level, norm(raw_h), custom])
    # an empty preamble (blank lines, comments, wrapper tags) is merged into the next section
    if len(sections) > 1 and not norm(span(sections[0][0], sections[0][1])):
        sections[1][0] = 0
        sections.pop(0)

    units: list[dict[str, Any]] = []
    doc_text = norm(body, st=stats) or title
    order = 0
    units.append(_unit(doc_id, doc_id, "document", [title], order, doc_text, body, count, parent=None))
    stack: list[tuple[int, str, list[str]]] = []  # (level, unit_id, heading_path)
    used_paths: Counter[str] = Counter()
    used_anchors: Counter[str] = Counter()
    for s, e, level, htext, custom in sections:
        if level == 0:
            hpath, parent, slugpath = [title], doc_id, "_intro"
        else:
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else doc_id
            parent_path = stack[-1][2] if stack else [title]
            hpath = parent_path + [htext or ""]
            slugpath = "/".join(slug(h) for h in hpath[1:])
        used_paths[slugpath] += 1
        if used_paths[slugpath] > 1:
            slugpath += f"~{used_paths[slugpath]}"
        sec_id = f"{doc_id}#{slugpath}"
        anchor = None
        if level:
            base = custom or heading_anchor(htext or "")
            anchor = base if not used_anchors[base] else f"{base}-{used_anchors[base]}"
            used_anchors[base] += 1
            stack.append((level, sec_id, hpath))
        raw = span(s, e)
        order += 1
        sec_text = norm(raw) or (htext or title)
        units.append(
            _unit(
                sec_id,
                doc_id,
                "section",
                hpath,
                order,
                sec_text,
                raw,
                count,
                parent=parent,
                extra={"heading_level": level, "anchor": anchor},
            )
        )

        # ---- blocks of this section
        inner = [b for b in blocks if b.kind != "heading" and s <= b.start < e and not (level and b.start == s)]
        spans: list[tuple[int, int, str]] = []
        for k, b in enumerate(inner):
            be = inner[k + 1].start if k + 1 < len(inner) else e
            spans.append((b.start, be, b.kind))
        merged: list[list[Any]] = []
        pending_start = None
        for a, b_, kind in spans:
            raw_b = span(a, b_)
            if dialect.tag_only(raw_b) or not norm(raw_b, is_code=(kind == "code_block")):
                # markup tags / comments alone: closers join the previous block, the rest the next one
                if merged and dialect.only_closers(raw_b):
                    merged[-1][1] = b_
                elif pending_start is None:
                    pending_start = a
                continue
            if pending_start is not None:
                a, pending_start = pending_start, None
            merged.append([a, b_, kind])
        if pending_start is not None and merged:
            merged[-1][1] = e
        for k, (a, b_, kind) in enumerate(merged, 1):
            raw_b = span(a, b_)
            order += 1
            units.append(
                _unit(
                    f"{sec_id}#{TYPE_LETTER[kind]}{k}",
                    doc_id,
                    kind,
                    hpath,
                    order,
                    norm(raw_b, is_code=(kind == "code_block"), st=stats),
                    raw_b,
                    count,
                    parent=sec_id,
                )
            )

    doc = {
        "doc_id": doc_id,
        "snapshot_sha": snapshot_sha,
        "title": title,
        "front_matter": _jsonable(fm),
        "content_hash": sha256_text(doc_text),
        "n_units": len(units),
        "n_tokens": units[0]["n_tokens"],
    }
    return doc, units

"""Markdown -> units and edges, dialect-free (ported from kms-dataset; behaviour kept byte for byte).

Text helpers first, then links and rule-based edges (`build_edges`), then the document > section > block split
(`parse_document`)."""

from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from itertools import accumulate
from typing import Any
from urllib.parse import unquote, urlsplit

import yaml
from markdown_it import MarkdownIt

from depgraph.core.files import sha256_text
from depgraph.ingest.dialects import Dialect, Link

MD = MarkdownIt("commonmark").enable("table")

_FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.S)
_WS_RE = re.compile(r"(?<=\S)[ \t]{2,}")
_CUSTOM_ID_RE = re.compile(r"\s*\{#([^}]+)\}\s*$")


def split_front_matter(text: str) -> tuple[dict[str, Any], str, str | None]:
    """Return (front_matter, body, error). TOML (+++) front matter is reported as an error and left in the body."""
    if text.startswith("+++"):
        return {}, text, "toml_front_matter"
    m = _FM_RE.match(text)
    if not m:
        return {}, text, "no_front_matter"
    try:
        fm = yaml.safe_load(m.group(1)) or {}
        if not isinstance(fm, dict):
            return {}, text[m.end() :], "front_matter_not_mapping"
        return fm, text[m.end() :], None
    except yaml.YAMLError:
        return {}, text[m.end() :], "front_matter_yaml_error"


def source_lines(text: str) -> list[str]:
    """Lines with their ends, split where markdown-it splits them (str.splitlines also splits at U+2028, form feed,
    U+0085 ..., which shifts every line number after one)."""
    return list(io.StringIO(text, newline=""))


def clean(text: str, is_code: bool = False) -> str:
    """Normalisation after dialect rendering: drop HTML comments, trailing spaces, runs of spaces (not in code),
    3+ blank lines; strip; NFC."""
    t = _drop_comments(text)
    lines = [ln.rstrip() for ln in t.split("\n")]
    if not is_code:
        lines = [_WS_RE.sub(" ", ln) for ln in lines]
    t = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
    if not is_code:
        t = t.strip()
    return unicodedata.normalize("NFC", t)


def _drop_comments(text: str) -> str:
    """Remove HTML comments, but keep what a code block or a code span shows: that is the page's content."""
    if "<!--" not in text:
        return text
    lines = source_lines(text)

    def prose(a: int, b: int) -> str:
        return _COMMENT_RE.sub(lambda m: m.group(0) if m.group(1) else "", "".join(lines[a:b]))

    out, at = [], 0
    for t in MD.parse(text):
        if t.type in ("fence", "code_block") and t.map and t.map[0] >= at:
            out += [prose(at, t.map[0]), "".join(lines[t.map[0] : t.map[1]])]
            at = t.map[1]
    return "".join([*out, prose(at, len(lines))])


def slug(s: str) -> str:
    """Letters, digits and combining marks (Thai vowels and tones, Devanagari matras, dakuten) of `s`, lower case,
    spaces and `_` as `-`. Marks are kept so `มี`, `มิ` and `ม` get different ids (QA-012); an
    ASCII-only heading gives the same id as before (NFKC and NFKD agree on ASCII)."""
    s = unicodedata.normalize("NFKC", s).lower()
    s = "".join(c for c in s if c.isalnum() or c in "_-" or c.isspace() or unicodedata.category(c).startswith("M"))
    return re.sub(r"[\s_]+", "-", s).strip("-") or "x"


def heading_anchor(text: str) -> str:
    """GitHub-style auto heading id (also Hugo/goldmark's default)."""
    s = text.lower()
    # keep combining marks (Thai vowels and tones, accents in NFD text), as GitHub and Hugo do
    s = "".join(c for c in s if c in "-_ " or c.isalnum() or unicodedata.category(c).startswith("M"))
    return s.replace(" ", "-")


def custom_heading_id(raw_heading: str) -> tuple[str, str | None]:
    """Split `Title {#id}` into ("Title", "id")."""
    m = _CUSTOM_ID_RE.search(raw_heading)
    custom = m.group(1).strip().lstrip("#") if m else None
    return _CUSTOM_ID_RE.sub("", raw_heading), custom


def reference_defs(body: str) -> dict[str, Any]:
    """Reference-style link definitions (`[s]: /url`) of a whole document."""
    env: dict[str, Any] = {}
    MD.parse(body, env)
    refs: dict[str, Any] = env.get("references", {})
    return refs


def classify_href(href: str, docs_url_prefix: str | None = None, site_hosts: tuple[str, ...] = ()) -> str:
    """Kind of a link target. `docs_url_prefix`/`site_hosts` mark site paths and absolute URLs that stay inside."""
    if not href:
        return "empty"
    if href.startswith("#"):
        return "same_page_anchor"
    parts = urlsplit(href)
    if parts.scheme in ("http", "https"):
        if parts.netloc.lower() in site_hosts and docs_url_prefix and parts.path.startswith(docs_url_prefix):
            return "absolute_url_to_docs"
        return "external"
    if parts.scheme:
        return f"scheme_{parts.scheme}"
    if docs_url_prefix and href.startswith(docs_url_prefix):
        return "site_path_docs"
    if href.startswith("/"):
        return "site_path_other"
    return "relative"


# ---------------------------------------------------------------- links and edges
# Links and rule-based edges (kms-dataset v0.2 Phase 4 `graph.build_edges`, unchanged in behaviour).
#
# CONTAINS: parent unit -> child unit. REFERENCES: from the block (or a section's heading part) that holds the link
# to the target document, or to the target section when the link's #anchor matches one. Only targets inside the
# corpus become edges; everything else is counted.

HTML_LINK_RE = re.compile(r"""<a\s[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)
CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\n[ \t]*\n).)+?\1", re.S)  # a code span never crosses a blank line
_COMMENT_RE = re.compile(CODE_SPAN_RE.pattern + r"|<!--.*?-->", re.S)  # group 1 is set for a code span (kept)
MD_LINK_RE = re.compile(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])")  # [text](url), [text][ref] -> text


# why a link names no document (unresolved_links.jsonl `reason`); every other failure is "no_matching_file"
UNRESOLVED_REASON = {"ambiguous": "ambiguous", "outside_root": "outside_root"}


def corpus_edge_id(source: str, target: str, etype: str) -> str:
    """Id of a corpus edge (kms-dataset's `graph.edge_id`; the graph stages use `schemas.edge_id`)."""
    return hashlib.sha256(f"{source}\x1f{target}\x1f{etype}".encode()).hexdigest()[:32]


def without_code(src: str, tokens: list[Any] | None = None) -> str:
    """`src` with code blocks blanked (lines kept) and code spans removed: a link shown there is an example."""
    lines = source_lines(src)
    for t in tokens if tokens is not None else MD.parse(src):
        if t.type in ("fence", "code_block") and t.map:
            lines[t.map[0] : t.map[1]] = ["\n"] * (t.map[1] - t.map[0])
    return CODE_SPAN_RE.sub("", "".join(lines))


def markdown_and_html_links(
    src: str, refs: dict[str, Any], kind_href: Callable[[str], tuple[str, str, str]]
) -> list[Link]:
    """Markdown links (incl. reference-style, defined anywhere in the document) and HTML <a> links in `src`.

    `kind_href(href)` returns (kind, href, raw_link) for the dialect."""
    out: list[Link] = []
    env = {"references": dict(refs)}
    tokens = MD.parse(src, env)
    for t in tokens:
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
    for m in HTML_LINK_RE.finditer(without_code(src, tokens)):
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
    from depgraph.ingest.links import HTML_ID_RE, match_anchor, mkdocs_slug, text_key

    anchors: dict[str, dict[str, str]] = defaultdict(dict)  # doc_id -> anchor -> section unit_id
    # other names of a section (MkDocs slug with its `_n` for repeats, heading text, HTML ids in its blocks)
    other: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    mk_used: dict[str, Counter[str]] = defaultdict(Counter)
    by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for u in units:  # in document order, as parse_document made them
        by_doc[u["doc_id"]].append(u)
        if u["unit_type"] == "section" and u.get("anchor"):
            anchors[u["doc_id"]].setdefault(u["anchor"].lower(), u["unit_id"])
            heading = MD_LINK_RE.sub(r"\1", u["heading_path"][-1] or "")
            mk = mkdocs_slug(heading)
            n = mk_used[u["doc_id"]][mk]
            mk_used[u["doc_id"]][mk] += 1
            for key in (mk if not n else f"{mk}_{n}", text_key(heading)):
                other[u["doc_id"]][key].add(u["unit_id"])
        elif u["unit_type"] not in ("section", "document") and u.get("parent_id"):
            for hid in HTML_ID_RE.findall(without_code(u["raw_text"])):  # an id in a code example names nothing
                other[u["doc_id"]][hid.lower()].add(u["parent_id"])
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

    found: list[tuple[str, dict[str, Any], Link]] = []  # (source doc, holder unit, link) of the whole corpus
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
        found.extend((doc_id, unit, ln) for unit, raw in holders for ln in dialect.extract_links(raw, refs))
    # site prefixes are learned from every link of the corpus before any link is resolved (links.py)
    for rule, votes in dialect.learn([ln["href"] for _, _, ln in found]).items():
        stats[f"learned_{rule}"] = votes  # learned_site_host:<host>, learned_base_path:<prefix>
    for doc_id, unit, ln in found:
        stats[f"form:{ln['form']}"] += 1
        target_doc, method = dialect.resolve(ln["kind"], ln["href"], doc_id)
        stats[f"method:{method}"] += 1
        if method in ("external", "static_generated", "asset"):
            continue
        if target_doc is None:
            unresolved.append(
                {
                    "doc_id": doc_id,
                    "unit_id": unit["unit_id"],
                    "href": ln["href"],
                    "form": ln["form"],
                    "kind": ln["kind"],
                    "reason": UNRESOLVED_REASON.get(method, "no_matching_file"),
                }
            )
            continue
        if target_doc not in in_scope:
            stats["target_out_of_scope"] += 1
            continue
        anchor = dialect.anchor_of(ln)
        target, anchor_ok = target_doc, None
        if anchor:
            sec = match_anchor(anchor, anchors[target_doc], other[target_doc])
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
    frag = ln["href"].partition("#")[2]
    return unquote(frag) if frag else None  # markdown-it percent-encodes non-ASCII: `#café` arrives as `#caf%C3%A9`


# ---------------------------------------------------------------- document > section > block
# Split one markdown document into units: document > section > block (kms-dataset v0.2 Phase 3, unchanged).
#
# Units at each level partition the text below them: the document's sections partition its body (front matter
# removed) line by line, and the blocks of a section partition the section's lines after the heading. So
# concatenating the raw_text of a document's sections, in order, gives back the body.
#
# Ids: document = doc_id; section = `<doc_id>#<slug/of/heading/path>` (`_intro` for text before the first heading,
# `~2`, `~3` for repeats); block = `<section_id>#<p|l|c|t><n>`.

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


@dataclass
class _Block:
    start: int
    kind: str  # heading | paragraph | list | code_block | table
    level: int = 0
    heading_inline: str = ""
    end: int = 0  # heading: the line after it (a setext heading takes two lines or more)


def _top_blocks(body: str) -> list[_Block]:
    out = []
    toks = MD.parse(body)
    for i, t in enumerate(toks):
        if t.level != 0 or t.map is None:
            continue
        if t.type == "heading_open":
            out.append(_Block(t.map[0], "heading", int(t.tag[1]), toks[i + 1].content, t.map[1]))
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
        "parent_id": parent,
    }
    if extra:
        u.update(extra)
    return u


def parse_document(
    doc_id: str,
    text: str,
    snapshot_sha: str | None,
    dialect: Dialect,
    stats: Counter[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(document record, units in order). `stats` collects dialect counters. No token counts: G1 counts the text it
    stores with the embedding tokenizer."""

    def norm(raw: str, is_code: bool = False, st: Counter[str] | None = None) -> str:
        return clean(dialect.render(raw, st), is_code)

    fm, body, _err = split_front_matter(text)
    lines = source_lines(body)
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
    units.append(_unit(doc_id, doc_id, "document", [title], order, doc_text, body, parent=None))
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
            base = custom or heading_anchor(MD_LINK_RE.sub(r"\1", htext or ""))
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
                parent=parent,
                extra={"heading_level": level, "anchor": anchor},
            )
        )

        # ---- blocks of this section
        inner = [b for b in blocks if b.kind != "heading" and s <= b.start < e and not (level and b.start == s)]
        if whole := dialect.unsplittable(raw):  # a block that begins inside one belongs to the block before it
            at = list(accumulate(map(len, lines[s:e]), initial=0))
            inner = [b for b in inner if not any(x < at[b.start - s] < y for x, y in whole)]
        spans: list[tuple[int, int, str]] = []
        # lines between the heading and the first block (link reference definitions make no block) go to that block
        body_start = next((h.end for h in heads if level and s <= h.start < e), s)
        for k, b in enumerate(inner):
            be = inner[k + 1].start if k + 1 < len(inner) else e
            lead = k == 0 and b.start > body_start and span(body_start, b.start).strip()
            spans.append((body_start if lead else b.start, be, b.kind))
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
    }
    return doc, units

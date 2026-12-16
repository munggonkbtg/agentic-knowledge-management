"""Which document already in `docs/` an uploaded file is probably a new version of (decision 95).

The system decides "update" from the path alone (`store.detect`), so `distruptions.md`, `disruptions-v2.md` or
`agent-101-20270103.md` would each become a new document. This module only suggests: it never sets `upload_as` or
`dest_path` (decision 78). The plan asks a person to confirm a new path that looks like a page (decision 120). Four
signals, each checked against every current document:

- same_name: the file names are equal once version / date / copy suffixes are cut (`disruptions-v2` = `disruptions`)
- similar_name: difflib ratio of those names >= 0.85 (`distruptions` / `disruptions` = 0.957)
- same_title: a front matter title or the first level-1 heading is equal (titles held by over 3 documents ignored)
- same_headings: Jaccard >= 0.5 of the headings that are not common (in over 2 % of documents), 3 or more each

"likely" needs two signals or one specific one: the headings, a name or title no other document has, or a name at
least 0.9 alike; anything else is "possible". On the 419 Kubernetes pages, ratio >= 0.9 joins 2 pairs of different
pages and >= 0.85 joins 11, heading Jaccard >= 0.5 joins 4, and 8 file names are shared by several pages.
"""

from __future__ import annotations

import difflib
import posixpath
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from depgraph.shared.files import iter_jsonl
from depgraph.shared.ingest.markdown import custom_heading_id, split_front_matter

Reason = Literal["same_name", "similar_name", "same_title", "same_headings"]
NAME_LIKELY, NAME_POSSIBLE, HEADINGS_MIN_JACCARD = 0.9, 0.85, 0.5
MIN_NAME_CHARS, MIN_HEADINGS, MAX_TITLE_DOCS, MAX_MATCHES = 5, 3, 3, 3
NO_NAME = {"_index", "index", "readme"}  # one per folder: the name says nothing about the document
SUFFIX_RE = re.compile(r"([-_ .](v\d+(\.\d+)*|\d{8}|\d{4}-\d{2}-\d{2}|copy|final|new|old|draft|\(\d+\)))+$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
FENCE_RE = re.compile(r"^ {0,3}(```|~~~)")


class Match(BaseModel):
    """A current document the file is probably a new version of."""

    model_config = ConfigDict(extra="forbid")

    path: str  # under docs/
    level: Literal["likely", "possible"]
    reasons: list[Reason]
    name_ratio: float | None = None  # with similar_name
    headings_shared: tuple[int, int] | None = None  # (shared, together) with same_headings


def norm(text: str) -> str:
    """Casefolded words; combining marks kept so Thai words stay whole (as `heading_anchor` does)."""
    s = unicodedata.normalize("NFC", text).casefold()
    return " ".join("".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in s).split())


def name_key(path: str) -> str:
    """The file name without `.md` and without version / date / copy suffixes; '' for index files."""
    stem = unicodedata.normalize("NFC", posixpath.splitext(posixpath.basename(path))[0]).casefold()
    if stem in NO_NAME:
        return ""
    return SUFFIX_RE.sub("", stem) or stem


def profile(text: str) -> tuple[set[str], set[str]]:
    """(titles, headings) of a markdown file: front matter title / linktitle and the first level-1 heading; every
    heading outside code fences. shortcut: a line scan, not the ingest parser, so HTML headings are not seen."""
    fm, body, _ = split_front_matter(text.lstrip("﻿").replace("\r\n", "\n"))
    titles = {norm(str(v)) for k, v in fm.items() if str(k).lower() in ("title", "linktitle") and v}
    headings: set[str] = set()
    first_h1, fenced = None, False
    for line in body.split("\n"):
        if FENCE_RE.match(line):
            fenced = not fenced
            continue
        m = None if fenced else HEADING_RE.match(line)
        h = norm(custom_heading_id(m.group(2))[0]) if m else ""
        if not h:
            continue
        headings.add(h)
        if m and len(m.group(1)) == 1 and first_h1 is None:
            first_h1 = h
    if first_h1:
        titles.add(first_h1)
    return titles - {""}, headings


@dataclass
class Known:
    path: str
    titles: set[str]
    name: str
    headings: set[str]


@dataclass
class Library:
    """The current documents, as `units.jsonl` of the run's corpus describes them."""

    docs: list[Known]
    common: set[str] = field(default_factory=set)  # headings in over 2 % of the documents (min 3)
    title_docs: Counter[str] = field(default_factory=Counter)
    name_docs: Counter[str] = field(default_factory=Counter)

    @classmethod
    def from_units(cls, units: Iterable[Mapping[str, Any]], id_prefix: str) -> Library:
        by_doc: dict[str, Known] = {}
        for u in units:
            path = u["doc_id"][len(id_prefix) :]
            k = by_doc.setdefault(path, Known(path, set(), name_key(path), set()))
            if u["unit_type"] == "document":
                k.titles.add(norm((u["heading_path"] or [""])[0]))
            elif u["unit_type"] == "section" and u.get("heading_level"):
                h = norm(u["heading_path"][-1])
                k.headings.add(h)
                if u["heading_level"] == 1:
                    k.titles.add(h)
        docs = list(by_doc.values())
        for k in docs:
            k.titles.discard("")
            k.headings.discard("")
        df = Counter(h for k in docs for h in k.headings)
        common = {h for h, n in df.items() if n > max(3, 0.02 * len(docs))}
        return cls(docs, common, Counter(t for k in docs for t in k.titles), Counter(k.name for k in docs if k.name))

    @classmethod
    def from_corpus(cls, corpus: Path, id_prefix: str) -> Library | None:
        """None when the run has no corpus yet (g0 never ran)."""
        units = corpus / "units.jsonl"
        return cls.from_units(iter_jsonl(units), id_prefix) if units.exists() else None


def find_matches(name: str, text: str, lib: Library, skip: str | None = None) -> list[Match]:
    """Current documents (not `skip`, the file's own path) the file named `name` with `text` probably updates."""
    key = name_key(name)
    titles, headings = profile(text)
    headings -= lib.common
    out: list[tuple[tuple[Any, ...], Match]] = []
    for k in lib.docs:
        if k.path == skip:
            continue
        reasons: list[Reason] = []
        ratio = None
        if key and k.name and key == k.name:
            reasons.append("same_name")
        elif min(len(key), len(k.name)) >= MIN_NAME_CHARS:
            r = difflib.SequenceMatcher(None, key, k.name).ratio()
            if r >= NAME_POSSIBLE:
                reasons.append("similar_name")
                ratio = round(r, 3)
        if any(lib.title_docs[t] <= MAX_TITLE_DOCS for t in titles & k.titles):
            reasons.append("same_title")
        theirs = k.headings - lib.common
        shared = len(headings & theirs)
        together = len(headings | theirs)
        jaccard = shared / together if together else 0.0
        if min(len(headings), len(theirs)) >= MIN_HEADINGS and jaccard >= HEADINGS_MIN_JACCARD:
            reasons.append("same_headings")
        if not reasons:
            continue
        # one signal alone is enough only when it is specific: a name or title no other document has, the headings,
        # or a name at least 0.9 alike; `overview.md` (4 pages) or the title "Configuration" (2) alone is "possible"
        specific = (
            "same_headings" in reasons
            or ("same_name" in reasons and lib.name_docs[key] == 1)
            or ("same_title" in reasons and any(lib.title_docs[t] == 1 for t in titles & k.titles))
            or (ratio or 0) >= NAME_LIKELY
        )
        possible = not specific and len(reasons) < 2
        m = Match(
            path=k.path,
            level="possible" if possible else "likely",
            reasons=reasons,
            name_ratio=ratio,
            headings_shared=(shared, together) if "same_headings" in reasons else None,
        )
        out.append(((not possible, len(reasons), ratio or 0.0, jaccard, k.path), m))
    out.sort(key=lambda x: x[0], reverse=True)
    return [m for _, m in out[:MAX_MATCHES]]


def describe(m: Match) -> str:
    """One line for a person: `path (similar file name 0.96, same title, 5/6 headings)`."""
    words = {
        "same_name": "same file name",
        "similar_name": f"similar file name {m.name_ratio}",
        "same_title": "same title",
        "same_headings": f"{m.headings_shared[0]}/{m.headings_shared[1]} headings" if m.headings_shared else "",
    }
    return f"{m.path} ({', '.join(words[r] for r in m.reasons)})"

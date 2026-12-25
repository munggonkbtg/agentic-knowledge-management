"""What a person must confirm, with a reason, before a commit: the high-risk rows of the upload
decision matrix (tests/regression/decisions/matrix.md). The plan lists them; `UploadService.commit` refuses
without a reason.

R3 much of the text goes · R4 keeps no section · R5 the bytes of an older version · R6 edited from another version ·
R7 version, date or status goes back · R8 marked new but the path exists · R10 same bytes as another page · R11 looks
like an update of another page · R12 like several pages · R15 twice in one job · R17 a sentence negated · R18 links of
other pages lose their target · R19 only front matter changes · R20 the page leaves the graph's scope.

Pure functions; plan.py calls them. The texts quote nothing from the page body: they are kept in job.json. Nothing
here decides what is newer: that is the uploader's `base_version`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from depgraph.graph.schemas import VersionRecord
from depgraph.ingest.markdown import split_front_matter

# 32 dev updates of K8s pages lose at most 15 % of their words; a page cut to 60 % passes 0.3 in 99 % of 353 pages
LOST_SHARE = 0.3
DATE_KEYS = ("date", "updated", "last_updated", "lastmod", "modified")
FINAL = {"final", "approved", "published", "released", "living"}
NOT_FINAL = {"draft", "review", "in review", "last call", "proposed", "wip"}
RUN_RE = re.compile(r"[a-z0-9]+|[^\x00-\x7f\s]+")
# shortcut: one line at a time, negation words only; a contradiction in other words needs a classifier (Q10)
NEGATION_RE = re.compile(r"\b(?:not|never|no)\b|(?<=can)not\b|n['’]t\b|ไม่|ห้าม", re.I)


class Review(BaseModel):
    """One thing a person confirms. `file_id` None: about the job as a whole."""

    model_config = ConfigDict(extra="forbid")

    rule: str
    file_id: str | None = None
    text: str  # also one of the plan's warnings

    @property
    def key(self) -> str:
        """What the confirming client sends back: it names what that client showed."""
        return f"{self.file_id or 'job'}:{self.rule}"


def parts(text: str) -> tuple[dict[str, Any], str]:
    """(front matter with lower-case keys, body) of a markdown file, line ends as ingest reads them."""
    fm, body, _ = split_front_matter(text.lstrip("﻿").replace("\r\n", "\n"))
    return {str(k).lower(): v for k, v in fm.items()}, body


def _tokens(text: str) -> Iterator[str]:
    """Words; a run of non-ASCII letters (Thai has no spaces) gives its runs of three characters."""
    for run in RUN_RE.findall(text.casefold()):
        if run.isascii():
            yield run
        else:
            yield from (run[i : i + 3] for i in range(max(1, len(run) - 2)))


def lost_share(old: str, new: str) -> float:
    """Share of the old body's words that the new body no longer has. Paragraphs found again word for word are
    kept (a moved paragraph is not lost); each other old paragraph is measured against the new paragraph, among
    those that are not such copies, that keeps most of it. So words that only appear somewhere else in the new
    text do not cancel a removed paragraph."""
    a, b = ([w for p in re.split(r"\n\s*\n", t) if (w := tuple(_tokens(p)))] for t in (old, new))
    left = Counter(b)
    changed = [p for p in a if not left[p] or left.subtract([p])]  # subtract() returns None: one copy is used up
    rest = [Counter(q) for q in left.elements()]
    lost = sum(min((sum((Counter(p) - q).values()) for q in rest), default=len(p)) for p in changed)
    return lost / max(1, sum(map(len, a)))


def negated(old: str, new: str) -> int:
    """How many lines of `new` are a line of `old` but for a negation ("must" -> "must not")."""

    def by_rest(lines: set[str]) -> dict[str, str]:
        return {"".join(NEGATION_RE.sub("", x).split()): x for x in lines}

    a, b = ({" ".join(x.split()) for x in t.split("\n") if x.strip()} for t in (old, new))
    gone, came = by_rest(a - b), by_rest(b - a)
    return sum(
        len(NEGATION_RE.findall(gone[k])) != len(NEGATION_RE.findall(came[k])) for k in gone.keys() & came.keys()
    )


def _numbers(value: Any) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(value)))


def _short(value: Any) -> str:
    s = " ".join(str(value).split())
    return s if len(s) <= 60 else s[:57] + "..."


def metadata_back(
    old: Mapping[str, Any], new: Mapping[str, Any], versions: Sequence[Any], same_body: bool
) -> list[str]:
    """Front matter that says the file is older than the current one. `versions`: the `version` of every stored
    version. shortcut: YAML reads an unquoted 1.10 as 1.1; quote such versions in the page."""
    out = []
    v = new.get("version")
    if v is not None and _numbers(v):
        top = max((x for x in versions if x is not None), key=_numbers, default=None)
        if top is not None and _numbers(v) < _numbers(top):
            out.append(f"version: {_short(v)} is older than {_short(top)}, already stored")
        elif not same_body and _numbers(v) == _numbers(old.get("version")):
            out.append(f"version: {_short(v)} stays the same but the text differs")
    for k in DATE_KEYS:
        a, b = (str(d.get(k) or "")[:10] for d in (old, new))
        if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", x) for x in (a, b)) and b < a:
            out.append(f"{k}: {b} is before {a}")
    a, b = (str(d.get("status") or "").strip().lower() for d in (old, new))
    if a in FINAL and b in NOT_FINAL:
        out.append(f"status: {_short(old['status'])} -> {_short(new['status'])}")
    return out


def update_reviews(
    path: str, old: str, new: str, sections_removed: int, sections_before: int, stored_versions: Sequence[Any]
) -> list[tuple[str, str]]:
    """(rule, text) of an update, from the two texts: R3, R7, R17, R19."""
    (fm_a, a), (fm_b, b) = parts(old), parts(new)
    out = []
    lost = lost_share(a, b)
    if lost >= LOST_SHARE:
        out.append(
            ("R3", f"{path}: {lost:.0%} of the current text is gone ({sections_removed} of {sections_before} sections "
                   "removed); the whole page is replaced, so a partial file deletes the rest")
        )  # fmt: skip
    if back := metadata_back(fm_a, fm_b, stored_versions, a == b):
        out.append(("R7", f"{path}: front matter goes back ({'; '.join(back)})"))
    if flips := negated(a, b):
        out.append(("R17", f'{path}: {flips} line(s) now say the opposite (a "not" or "no" was added or removed)'))
    if a == b and fm_a != fm_b:
        keys = sorted(k for k in fm_a.keys() | fm_b.keys() if fm_a.get(k) != fm_b.get(k))
        out.append(("R19", f"{path}: only metadata changes ({', '.join(keys)})"))  # no values: they may name people
    return out


def history_reviews(
    path: str, sha256: str, base: int | None, records: Sequence[VersionRecord]
) -> list[tuple[str, str]]:
    """(rule, text) of an update, from the document's version records: R5, R6."""
    current = next((r for r in records if r.is_current), None)
    if current is None:
        return []
    out = []
    same = [r for r in records if not r.is_current and r.content_hash == sha256]
    if same:
        r = same[-1]
        out.append(("R5", f"{path}: identical to version {r.order} of {r.created_at}; an older version would "
                          f"become current again, in place of version {current.order}"))  # fmt: skip
    if base is not None and base != current.order:
        out.append(("R6", f"{path}: based on version {base}, but version {current.order} is current since "
                          f"{current.created_at}; what came after version {base} would be lost"))  # fmt: skip
    elif base is None and current.order > 1 and not same:  # version 1: nobody else's work can be lost
        out.append(("R6", f"{path}: version {current.order} is current since {current.created_at}; say which version "
                          "this file was edited from (base_version)"))  # fmt: skip
    return out

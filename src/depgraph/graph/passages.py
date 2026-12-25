"""Passage nodes: one section's own blocks packed into pieces that fit the embedding model (`PASSAGE_VERSION`).

Pure functions: token counters come in as parameters, so the tests run
without a tokenizer. No LLM, no overlap, never across a section boundary, nothing repeated (a table split into
pieces does not repeat its header in v1).

Per section, with its child blocks in order (text already masked):

1. Lead-in grouping: a paragraph ending in ":" stays with the block after it.
2. A group that does not fit `max_tokens` is split back into its blocks; a block that still does not fit is split
   by its kind (list: top-level items, table: rows, code: lines, paragraph: sentences), then at whitespace, then
   into token windows at the tokenizer's token starts that do not split a grapheme (Thai and other text without
   spaces). Its pieces are packed up to `target_tokens` and flagged `split_block`. Every cut keeps the original
   characters: a split block's pieces, rejoined with their separators, are the block text byte for byte.
3. Greedy packing: the next group joins the open passage while the passage stays within `target_tokens`.
4. A last passage shorter than `min_tokens` is merged into the one before when the result fits `max_tokens`.

The budget is counted on what the model is given: the heading path (when `heading_prefix`), a blank line and the
text, through `count_embed` (which adds the model's prefix and special tokens).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from depgraph.core.config import PassageConfig
from depgraph.core.files import sha256_text
from depgraph.graph.schemas import Edge, Passage, edge_id

PASSAGE_VERSION = "passage-v3"  # bump when the packing rules change; part of G1's fingerprint
# (v2: split pieces of one block rejoined with their own separator; min_tokens on the text alone;
#  v3: original whitespace kept at every cut, token windows instead of characters, CJK sentence ends)
BLOCK_SEP = "\n\n"
HEADING_SEP = " > "

_LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])(?:\s|$)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])\s*")
_SPACE = re.compile(r"\s+")
# the rest of a setext heading: its further text lines (no blank line among them) and the underline
SETEXT_UNDERLINE = re.compile(r"\A(?:[^\n]*\S[^\n]*\n)*? {0,3}(?:=+|-+)[ \t]*(?:\n|\Z)")


@dataclass(frozen=True)
class _Piece:
    unit_id: str
    text: str
    split: bool  # part of a block that was split
    join: str = BLOCK_SEP  # separator before this piece when it follows a piece of the same split block


Counter_ = Callable[[str], int]
Offsets = Callable[[str], list[tuple[int, int]]]  # (start, end) character offsets of the tokens of a text
Atom = tuple[str, str]  # (the original text between the previous atom and this one, this atom's text)


def embed_input(heading_path: Sequence[str], text: str, heading_prefix: bool) -> str:
    """The text the embedding model is given for a passage (before the model's own prefix)."""
    return HEADING_SEP.join(heading_path) + BLOCK_SEP + text if heading_prefix else text


def _join(pieces: Sequence[_Piece]) -> str:
    """Pieces joined: blocks by a blank line, consecutive pieces of one split block by the separator they were cut
    on (so a table or list packed back together stays one table or list)."""
    out: list[str] = []
    for i, p in enumerate(pieces):
        if i:
            prev = pieces[i - 1]
            out.append(p.join if p.split and prev.split and prev.unit_id == p.unit_id else BLOCK_SEP)
        out.append(p.text)
    return "".join(out)


# ---------------------------------------------------------------- splitting one block


def _cut(text: str, sep: re.Pattern[str]) -> list[Atom]:
    """`text` cut at each match of `sep`; the matched text becomes the next atom's join, so joining the atoms gives
    `text` back. A match at the very start or end stays inside the first / last atom."""
    out: list[Atom] = []
    pos, join = 0, ""
    for m in sep.finditer(text):
        if m.start() == 0 or m.end() == len(text) or m.start() == pos and m.group() == "":
            continue
        out.append((join, text[pos : m.start()]))
        pos, join = m.end(), m.group()
    out.append((join, text[pos:]))
    return out


def _atoms(unit_type: str, text: str) -> list[Atom]:
    """The block's text cut at its natural boundaries, each atom with the original text before it."""
    lines = text.split("\n")
    if unit_type == "list":
        items: list[list[str]] = []
        for line in lines:
            if not items or _LIST_ITEM.match(line):
                items.append([line])
            else:
                items[-1].append(line)
        return [("\n" if i else "", "\n".join(it)) for i, it in enumerate(items)]
    if unit_type in ("table", "code_block"):
        return [("\n" if i else "", line) for i, line in enumerate(lines)]
    return _cut(text, _SENTENCE_END)


def _cut_ok(text: str, i: int) -> bool:
    """A cut before text[i] keeps every grapheme whole: not before a combining mark, joiner, variation selector,
    emoji skin tone or Thai SARA AM / LAKKHANGYAO, not after a ZWJ or a Thai leading vowel (U+0E40-U+0E44), not
    between two regional indicators (a flag is two of them; a run of flags stays whole)."""
    ch, prev = text[i], text[i - 1]
    return not (
        unicodedata.category(ch).startswith("M")
        or ch in "\u200c\u200d\u0e33\u0e45"
        or "\ufe00" <= ch <= "\ufe0f"
        or "\U0001f3fb" <= ch <= "\U0001f3ff"
        or prev == "\u200d"
        or "\u0e40" <= prev <= "\u0e44"
        or _regional(prev)
        and _regional(ch)
    )


def _regional(ch: str) -> bool:
    return "\U0001f1e6" <= ch <= "\U0001f1ff"  # regional indicator letters A-Z


def token_windows(text: str, offsets: list[tuple[int, int]], fits: Callable[[str], bool]) -> list[str]:
    """`text` as consecutive slices, each the longest that satisfies `fits`, cut only at token starts (`offsets` of
    `text`'s tokens) that keep graphemes whole; "".join(result) == text. Binary search over the cut points: a few
    `fits` calls per window, and each window is checked with the real counter. A span between two cut points that
    does not fit on its own stays whole (nothing smaller exists); the caller's over-limit check reports it."""
    n = len(text)
    cuts = sorted({a for a, _ in offsets if 0 < a < n and _cut_ok(text, a)}) + [n]
    out: list[str] = []
    start = first = 0
    while start < n:
        lo, hi, best = first, len(cuts) - 1, first
        while lo <= hi:  # largest end that fits; token counts grow with the slice (merges may wobble by one)
            mid = (lo + hi) // 2
            if fits(text[start : cuts[mid]]):
                best, lo = mid, mid + 1
            else:
                hi = mid - 1
        out.append(text[start : cuts[best]])
        start, first = cuts[best], best + 1
    return out


def _fit(
    atoms: list[Atom], fits: Callable[[str], bool], budget_fits: Callable[[str], bool], offsets: Offsets
) -> list[Atom]:
    """Pack atoms greedily into chunks that satisfy `budget_fits`; an atom over the hard cap (`fits`) is cut at
    whitespace, else into token windows. Returns (original text before the chunk, chunk)."""
    out: list[Atom] = []
    cur: Atom | None = None
    for join, atom in atoms:
        if not fits(atom):
            if cur:
                out.append(cur)
                cur = None
            words = _cut(atom, _SPACE)
            if len(words) > 1:
                inner = _fit(words, fits, budget_fits, offsets)
            else:
                inner = [("", w) for w in token_windows(atom, offsets(atom), budget_fits)]
            out.append((join, inner[0][1]))  # the first chunk starts where the atom did
            out.extend(inner[1:])
            continue
        if cur is None:
            cur = (join, atom)
        elif budget_fits(cur[1] + join + atom):
            cur = (cur[0], cur[1] + join + atom)
        else:
            out.append(cur)
            cur = (join, atom)
    if cur:
        out.append(cur)
    return out


def split_block(
    block: Mapping[str, Any], fits: Callable[[str], bool], budget_fits: Callable[[str], bool], offsets: Offsets
) -> list[_Piece]:
    """A block as one piece if it fits the hard cap, else as pieces cut by its kind (each flagged split)."""
    text = str(block["text"])
    if fits(text):
        return [_Piece(block["unit_id"], text, False)]
    chunks = _fit(_atoms(str(block["unit_type"]), text), fits, budget_fits, offsets)
    return [_Piece(block["unit_id"], c, True, j) for j, c in chunks]


# ---------------------------------------------------------------- one section


def _lead_in_groups(blocks: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    """Blocks grouped so that a paragraph ending in ':' stays with the block after it."""
    groups: list[list[Mapping[str, Any]]] = []
    joining = False
    for b in blocks:
        if joining:
            groups[-1].append(b)
        else:
            groups.append([b])
        joining = b["unit_type"] == "paragraph" and str(b["text"]).rstrip().endswith(":")
    return groups


def pack_section(
    heading_path: Sequence[str],
    blocks: Sequence[Mapping[str, Any]],
    count_embed: Counter_,
    offsets: Offsets,
    cfg: PassageConfig,
    max_tokens: int,
) -> list[list[_Piece]]:
    """The section's blocks (in order) as passages, each a list of pieces. Deterministic."""

    def cost(text: str) -> int:
        return count_embed(embed_input(heading_path, text, cfg.heading_prefix))

    def fits(text: str) -> bool:
        return cost(text) <= max_tokens

    def budget_fits(text: str) -> bool:
        return cost(text) <= cfg.target_tokens

    # steps 1-2: elements to pack, each a list of pieces that must stay together
    elements: list[list[_Piece]] = []
    for group in _lead_in_groups(blocks):
        whole = [_Piece(b["unit_id"], str(b["text"]), False) for b in group]
        if fits(_join(whole)):
            elements.append(whole)
            continue
        for b in group:
            pieces = split_block(b, fits, budget_fits, offsets)
            elements.extend([p] for p in pieces)

    # step 3: greedy packing up to target_tokens
    passages: list[list[_Piece]] = []
    for el in elements:
        if passages and budget_fits(_join([*passages[-1], *el])):
            passages[-1].extend(el)
        else:
            passages.append(list(el))

    # step 4: merge a short tail
    if len(passages) >= 2:
        tail = passages[-1]
        merged = [*passages[-2], *tail]
        # the tail's own text: embedding tokens minus what every passage of this section carries anyway (heading
        # path when `heading_prefix`, the model's prefix and special tokens)
        if cost(_join(tail)) - cost("") < cfg.min_tokens and fits(_join(merged)):
            passages[-2:] = [merged]
    return passages


def build_passages(
    section: Mapping[str, Any],
    blocks: Sequence[Mapping[str, Any]],
    count_embed: Counter_,
    count_tokens: Counter_,
    offsets: Offsets,
    cfg: PassageConfig,
    max_tokens: int,
    run_id: str,
) -> list[Passage]:
    """Passage nodes of one section.

    `section`: node_id, doc_id, heading_path. `blocks`: the section's own child blocks (unit_id, unit_type, text,
    order), masked text. `count_embed`: tokens the embedding model sees for a string (its prefix and special tokens
    included). `count_tokens`: the same tokenizer on the text alone, for `n_tokens`. `offsets`: token offsets of a
    text, for cutting text without spaces."""
    ordered = sorted(blocks, key=lambda b: (b["order"], b["unit_id"]))
    heading_path = list(section["heading_path"])
    out: list[Passage] = []
    for k, pieces in enumerate(pack_section(heading_path, ordered, count_embed, offsets, cfg, max_tokens), start=1):
        text = _join(pieces)
        out.append(
            Passage(
                node_id=f"{section['node_id']}#psg{k}",
                doc_id=section["doc_id"],
                parent_id=section["node_id"],
                heading_path=heading_path,
                order=k,
                text=text,
                content_hash=sha256_text(text),
                n_tokens=count_tokens(text),
                n_tokens_embed=count_embed(embed_input(heading_path, text, cfg.heading_prefix)),
                unit_ids=list(dict.fromkeys(p.unit_id for p in pieces)),
                split_block=any(p.split for p in pieces),
                passage_version=PASSAGE_VERSION,
                run_id=run_id,
            )
        )
    return out


def passage_edges(passages: Sequence[Passage], run_id: str) -> list[Edge]:
    """CONTAINS Section -> Passage and NEXT_PASSAGE between consecutive passages of one section."""
    out: list[Edge] = []
    by_section: dict[str, list[Passage]] = {}
    for p in passages:
        by_section.setdefault(p.parent_id, []).append(p)
    for sec, ps in by_section.items():
        ps = sorted(ps, key=lambda p: p.order)
        for p in ps:
            out.append(_edge("CONTAINS", sec, p.node_id, run_id))
        for a, b in zip(ps, ps[1:], strict=False):
            out.append(_edge("NEXT_PASSAGE", a.node_id, b.node_id, run_id))
    return out


def _edge(etype: str, source: str, target: str, run_id: str) -> Edge:
    return Edge(
        edge_id=edge_id(etype, source, target),
        edge_type=etype,  # type: ignore[arg-type]
        source=source,
        target=target,
        cross_document=False,
        directed=True,
        method=PASSAGE_VERSION,
        run_id=run_id,
    )


# ---------------------------------------------------------------- checks


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def section_body(section_text: str, heading_level: int) -> str:
    """The section's own text without its heading line (an `_intro` section, level 0, has none)."""
    if heading_level == 0:
        return section_text
    head, _, body = section_text.partition("\n")
    if head.lstrip().startswith("#"):
        return body
    return SETEXT_UNDERLINE.sub("", body, count=1)  # `Title` + `=====`: the heading takes two lines, or more


def coverage_ok(
    section_text: str, heading_level: int, passages: Sequence[Passage], first_block: str | None = None
) -> bool:
    """The passages, joined, hold the section's own text: equal once whitespace is removed.

    When the section's first block is its own heading line (ingest repeats the heading as a paragraph block after
    an HTML comment right above it, e.g. `<!-- overview -->` in K8s pages), the whole text, heading included,
    is what the passages must hold."""
    got = _squash("".join(p.text for p in passages))
    body = section_body(section_text, heading_level)
    heading_line = section_text.split("\n", 1)[0]
    if heading_level and first_block is not None and _squash(first_block) == _squash(heading_line):
        body = section_text
    return got == _squash(body)

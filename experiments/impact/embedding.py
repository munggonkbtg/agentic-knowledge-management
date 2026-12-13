"""Embedding top-k: a dense-retrieval baseline that uses no graph (in the spirit of ERASE's embedding retrieval).

Section vectors are G2's (`embeddings.npy` + `embeddings_ids.json` of the base run), so a section is embedded the
same way as for RELATED. The query document is cut into pieces along its markdown headings; a piece longer than
`embedding.max_tokens` (prefix and special tokens counted, as the model sees) is cut again at blank lines, then at line
ends, then at spaces, then into token windows (text without spaces, e.g. Thai; `passages.token_windows`), so
no piece is truncated by the model. A section's score is its best cosine with any piece: one changed paragraph in a
long document then still finds the sections about it.

All queries are embedded in ONE call (`encode_queries`), because `embed_texts` loads the model per call; vectors
come from the shared cache (`<paths.cache>/embeddings.sqlite`) where it has them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence

import numpy as np

from depgraph.shared.passages import token_windows

TokenCount = Callable[[str], int]
Offsets = Callable[[str], list[tuple[int, int]]]  # token offsets of a text (`embedding_token_offsets`)
Embed = Callable[[list[str]], np.ndarray]  # texts -> one row per text

_HEADING = re.compile(r"^#{1,6}\s")
_FENCES = ("```", "~~~")


def heading_parts(text: str) -> list[str]:
    """`text` cut before every markdown heading outside a code fence; empty parts dropped, each part stripped."""
    parts: list[str] = []
    cur: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        mark = line.lstrip()[:3]
        if mark in _FENCES:
            fence = None if fence == mark else (fence or mark)
        elif fence is None and _HEADING.match(line) and any(x.strip() for x in cur):
            parts.append("\n".join(cur).strip())
            cur = []
        cur.append(line)
    if any(x.strip() for x in cur):
        parts.append("\n".join(cur).strip())
    return parts


def fit(text: str, count: TokenCount, budget: int, offsets: Offsets) -> list[str]:
    """`text` as pieces of at most `budget` tokens, cut at the coarsest separator that has more than one piece;
    a single word over the budget is cut into token windows."""
    if count(text) <= budget:
        return [text]
    for sep in ("\n\n", "\n", " "):
        pieces = [p.strip() for p in text.split(sep) if p.strip()]
        if len(pieces) > 1:
            return _pack(pieces, sep, count, budget, offsets)
    return token_windows(text, offsets(text), lambda t: count(t) <= budget)


def _pack(pieces: Sequence[str], sep: str, count: TokenCount, budget: int, offsets: Offsets) -> list[str]:
    """Greedy: consecutive pieces joined with `sep` while the join fits."""
    out: list[str] = []
    cur = ""
    for piece in pieces:
        for q in fit(piece, count, budget, offsets):
            joined = q if not cur else cur + sep + q
            if cur and count(joined) > budget:
                out.append(cur)
                cur = q
            else:
                cur = joined
    if cur:
        out.append(cur)
    return out


def split_query(text: str, count: TokenCount, budget: int, offsets: Offsets) -> list[str]:
    return [p for part in heading_parts(text) for p in fit(part, count, budget, offsets)]


def encode_queries(
    queries: Iterable[str], count: TokenCount, budget: int, embed: Embed, offsets: Offsets
) -> dict[str, np.ndarray]:
    """{query: unit-length matrix, one row per piece}; one `embed` call for every piece of every distinct query.
    A query with no text gets a 0-row matrix."""
    pieces = {q: split_query(q, count, budget, offsets) for q in dict.fromkeys(queries)}
    flat = list(dict.fromkeys(p for ps in pieces.values() for p in ps))
    if not flat:
        return {q: np.zeros((0, 0)) for q in pieces}
    vecs = np.asarray(embed(flat), dtype=np.float64)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    row = {p: i for i, p in enumerate(flat)}
    return {q: vecs[[row[p] for p in ps]] if ps else np.zeros((0, vecs.shape[1])) for q, ps in pieces.items()}


class EmbeddingScores:
    """The method: cosine of every candidate section with its nearest query piece.

    `row_of` / `matrix`: G2's section vectors (`load_section_embeddings`, rows unit length); `queries`: the output
    of `encode_queries`. A query that was not encoded is an error, not an empty ranking."""

    def __init__(self, row_of: dict[str, int], matrix: np.ndarray, queries: dict[str, np.ndarray]):
        self.row_of, self.matrix, self.queries = row_of, matrix, queries

    def __call__(self, query: str, candidates: Sequence[str]) -> dict[str, float]:
        q = self.queries[query]
        ids = [c for c in candidates if c in self.row_of]
        if q.shape[0] == 0 or not ids:
            return {}
        sims = (self.matrix[[self.row_of[c] for c in ids]] @ q.T).max(axis=1)
        return {c: float(v) for c, v in zip(ids, sims, strict=True)}

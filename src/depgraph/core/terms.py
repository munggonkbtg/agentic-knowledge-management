"""Definition-usage term handling for G4: normalisation, indexes and candidate matching (pure functions)."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np

_STRIP = re.compile(r"[`\"'*_()\[\]{}<>]")
_NONWORD = re.compile(r"[^\w\s./-]")
_WS = re.compile(r"\s+")


def singular(word: str) -> str:
    """Very light English singular for the last word only; applied the same way on both sides."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def normalise_term(term: str) -> str:
    """lowercase, NFKC, markup and punctuation removed, whitespace collapsed, last word singular."""
    t = unicodedata.normalize("NFKC", term).lower()
    t = _STRIP.sub(" ", t)
    t = _NONWORD.sub(" ", t)
    t = _WS.sub(" ", t).strip(" .-/")
    if not t:
        return ""
    words = t.split(" ")
    words[-1] = singular(words[-1])
    return " ".join(words)


def clean_terms(raw: object, limit: int) -> list[str]:
    """Keep up to `limit` distinct non-empty string terms, in the model's order."""
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for t in raw:
        if not isinstance(t, str):
            continue
        t = _WS.sub(" ", t).strip()
        n = normalise_term(t)
        if n and n not in seen:
            seen.add(n)
            out.append(t)
        if len(out) >= limit:
            break
    return out


@dataclass(frozen=True)
class Candidate:
    source: str  # the section that uses the term (dependent)
    target: str  # the section in another document that defines it (dependency)
    matched_term: str  # the term as the user section wrote it
    defined_term: str  # the term as the defining section wrote it
    match: str  # exact | embedding
    score: float
    section_cosine: float = 0.0  # e5 cosine of the two sections; breaks ties between equal term scores

    def record(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "matched_term": self.matched_term,
            "defined_term": self.defined_term,
            "match": self.match,
            "score": self.score,
            "section_cosine": self.section_cosine,
        }


def build_index(def_use: dict[str, dict], key: str) -> dict[str, list[tuple[str, str]]]:
    """normalised term -> [(node_id, original term)] for key 'defines' or 'uses'."""
    idx: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for node_id in sorted(def_use):
        for t in def_use[node_id].get(key, []):
            n = normalise_term(t)
            if n:
                idx[n].append((node_id, t))
    return dict(idx)


def match_candidates(
    def_use: dict[str, dict],
    doc_of: dict[str, str],
    similar: dict[str, list[tuple[str, float]]],
    per_section: int,
    section_cosine: Callable[[str, str], float] | None = None,
) -> list[Candidate]:
    """Pair each section with sections in OTHER documents that define a term it uses.

    `similar` maps a normalised used term to [(normalised defined term, cosine)] found by embedding
    (exact matches need not be listed). Per (user, definer) the best-scoring term is kept; then each user
    section keeps its `per_section` best definers: term score desc, exact before embedding, then the e5 cosine
    of the two sections desc (`section_cosine(user, definer)`), then node_id. Without the section cosine, ties
    among exact matches (all 1.0) would be decided by node_id, i.e. by alphabetical page path.
    """
    sim = section_cosine or (lambda a, b: 0.0)
    defs = build_index(def_use, "defines")
    best: dict[tuple[str, str], Candidate] = {}
    for user in sorted(def_use):
        own = {normalise_term(t) for t in def_use[user].get("defines", [])}
        for used in def_use[user].get("uses", []):
            u = normalise_term(used)
            if not u or u in own:
                continue
            options: list[tuple[str, str, float]] = [(u, "exact", 1.0)] if u in defs else []
            options += [(d, "embedding", s) for d, s in similar.get(u, []) if d != u and d in defs]
            for d_norm, how, score in options:
                for definer, d_orig in defs[d_norm]:
                    if doc_of[definer] == doc_of[user]:
                        continue
                    c = Candidate(
                        user, definer, used, d_orig, how, round(score, 6), round(float(sim(user, definer)), 6)
                    )
                    k = (user, definer)
                    if k not in best or _rank(c) < _rank(best[k]):
                        best[k] = c
    by_user: dict[str, list[Candidate]] = defaultdict(list)
    for c in best.values():
        by_user[c.source].append(c)
    out: list[Candidate] = []
    for user in sorted(by_user):
        out += sorted(by_user[user], key=_rank)[:per_section]
    return out


def _rank(c: Candidate) -> tuple:
    return (-c.score, c.match != "exact", -c.section_cosine, c.target, c.matched_term)


def unique_terms(def_use: dict[str, dict], key: str) -> list[str]:
    return sorted({normalise_term(t) for d in def_use.values() for t in d.get(key, []) if normalise_term(t)})


def nearest_defined(
    used: Iterable[str],
    defined: list[str],
    sims: np.ndarray,
    min_cosine: float,
    used_index: dict[str, int],
    def_index: dict[str, int],
) -> dict[str, list[tuple[str, float]]]:
    """For each used term, defined terms with cosine >= min_cosine (sims = used x defined matrix)."""
    out: dict[str, list[tuple[str, float]]] = {}
    for u in used:
        row = sims[used_index[u]]
        hits = [(d, float(row[def_index[d]])) for d in defined if float(row[def_index[d]]) >= min_cosine]
        if hits:
            out[u] = sorted(hits, key=lambda x: (-x[1], x[0]))
    return out

"""Code check that a quote returned by the LLM really occurs in the section text (never trust the LLM).

Matching is exact after a light normalisation applied to BOTH sides:
- Unicode NFKC, curly quotes/dashes to ASCII
- markdown emphasis and code markers (`*`, `` ` ``) removed, since models often drop them
- all whitespace runs collapsed to one space
- the quote's own surrounding quote marks, ellipses and trailing sentence punctuation trimmed
Case, words and word order must match. Quotes shorter than MIN_CHARS do not count as evidence.
"""

from __future__ import annotations

import re
import unicodedata

MIN_CHARS = 8
_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                        "–": "-", "—": "-", " ": " "})
_MARKUP = re.compile(r"[`*]")
_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_TRANS)
    t = _MARKUP.sub("", t)
    return _WS.sub(" ", t).strip()


def clean_quote(quote: str) -> str:
    q = normalise(quote)
    q = q.strip(" \"'")
    q = re.sub(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$", "", q)
    return q.rstrip(" .,;:").strip(" \"'")


def quote_found(quote: str | None, text: str) -> bool:
    if not isinstance(quote, str):
        return False
    q = clean_quote(quote)
    return len(q) >= MIN_CHARS and q in normalise(text)

"""BM25 over the knowledge base's sections: the baseline that uses no model and no graph.

Okapi BM25 (k1, b) with each distinct query term counted once: the query is a whole document, so its own term
counts say how long it is, not what matters in it. Tokens are lowercase words; a run joined by `. _ / : -`
(`/etc/kubernetes/manifests`, `kube-apiserver`, `v1.20`) is also kept whole, so a path or a flag matches as one
term as well as by its parts.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

_WORD = re.compile(r"[a-z0-9]+")
_COMPOUND = re.compile(r"[a-z0-9]+(?:[._/:-]+[a-z0-9]+)+")


def tokenize(text: str) -> list[str]:
    t = text.lower()
    return _WORD.findall(t) + _COMPOUND.findall(t)


class BM25:
    def __init__(self, docs: dict[str, str], k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.ids = sorted(docs)
        self.length: dict[str, int] = {}
        self.postings: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for doc_id in self.ids:
            tf = Counter(tokenize(docs[doc_id]))
            self.length[doc_id] = sum(tf.values())
            for term, n in tf.items():
                self.postings[term].append((doc_id, n))
        n_docs = len(self.ids)
        self.avg_len = sum(self.length.values()) / n_docs if n_docs else 0.0
        self.idf = {t: math.log(1 + (n_docs - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}

    def scores(self, query: str) -> dict[str, float]:
        """BM25 score of every document sharing a term with `query` (documents sharing none are left out)."""
        out: dict[str, float] = defaultdict(float)
        for term in sorted(set(tokenize(query))):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for doc_id, tf in self.postings[term]:
                norm = self.k1 * (1 - self.b + self.b * self.length[doc_id] / self.avg_len)
                out[doc_id] += idf * tf * (self.k1 + 1) / (tf + norm)
        return dict(out)

"""Which files of a dataset are documents (ported from kms-dataset `corpus.scope_reason`, rules now data)."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from depgraph.core.dataset_spec import ScopeRules


@lru_cache(maxsize=256)
def glob_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path glob: `**/` = any folders (or none), `**` = anything, `*` = within a folder, `?` = one char."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(path: str, patterns: list[str]) -> str | None:
    """The first pattern that matches `path`, or None."""
    return next((p for p in patterns if glob_regex(p).match(path)), None)


def scope_reason(rel_path: str, front_matter: dict[str, Any], rules: ScopeRules) -> str | None:
    """None if the file (path relative to docs/) is a document in scope, else a short reason."""
    if matches(rel_path, rules.include) is None:
        return "not_included"
    hit = matches(rel_path, rules.exclude)
    if hit is not None:
        return f"excluded:{hit}"
    for k in rules.exclude_front_matter_true:
        if front_matter.get(k) is True:
            return f"front_matter:{k}"
    if rules.exclude_readme and rel_path.rsplit("/", 1)[-1].upper().startswith("README"):
        return "readme"
    return None

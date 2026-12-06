"""Import rules from the README ("Code layout"), checked on the source with `ast` (nothing is imported).

- A stage (g0_corpus ... g5_neo4j) never imports another stage; what stages share lives in the shared modules.
- Shared modules (files, schemas, common, llm, depends, embedding, envcheck, related, neo4j_store) and ingest/
  never import a stage or the CLI.
- ingest/ uses only config, errors, files and itself: it knows nothing about the graph stages, LLM or e5.
- errors imports nothing; config only errors.
Imports inside functions count too.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
STAGE = re.compile(r"depgraph\.g\d_\w+")


def _modules() -> dict[str, set[str]]:
    """depgraph module -> the depgraph modules it imports."""
    out: dict[str, set[str]] = {}
    for p in sorted((SRC / "depgraph").rglob("*.py")):
        parts = p.relative_to(SRC).with_suffix("").parts
        mod = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        deps: set[str] = set()
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("depgraph"):
                # `from depgraph.ingest import hugo` imports the module depgraph.ingest.hugo
                deps.update(f"{n.module}.{a.name}" if n.module == "depgraph.ingest" else n.module for a in n.names)
            elif isinstance(n, ast.Import):
                deps.update(a.name for a in n.names if a.name.startswith("depgraph"))
        out[mod] = deps
    return out


MODULES = _modules()


def _under(mod: str, *prefixes: str) -> bool:
    return any(mod == p or mod.startswith(p + ".") for p in prefixes)


def _refused(mod: str, dep: str) -> str | None:
    """Why `mod` may not import `dep`, or None if it may."""
    if dep == mod:
        return None
    if mod == "depgraph.errors":
        return "errors imports nothing"
    if mod == "depgraph.config" and dep != "depgraph.errors":
        return "config imports only errors"
    ingest_ok = ("depgraph.ingest", "depgraph.config", "depgraph.errors", "depgraph.files")
    if _under(mod, "depgraph.ingest") and not _under(dep, *ingest_ok):
        return "ingest/ uses only config, errors, files and itself"
    if mod != "depgraph.cli" and dep == "depgraph.cli":
        return "nothing imports the CLI"
    if STAGE.fullmatch(dep) and mod != "depgraph.cli":
        return "only the CLI imports a stage"
    return None


@pytest.mark.parametrize("mod", sorted(MODULES))
def test_imports_follow_the_rules(mod: str):
    bad = {d: why for d in sorted(MODULES[mod]) if (why := _refused(mod, d))}
    assert not bad, f"{mod}: {bad}"


def test_rules_see_every_module():
    """Guard against the walk silently finding nothing (e.g. after a move)."""
    assert len([m for m in MODULES if STAGE.fullmatch(m)]) == 6
    assert {"depgraph.cli", "depgraph.errors", "depgraph.llm", "depgraph.ingest", "depgraph.ingest.markdown"} <= set(
        MODULES
    )


def test_a_violation_is_caught():
    assert _refused("depgraph.g4_depends_cross", "depgraph.g3_depends_within")  # stage -> stage
    assert _refused("depgraph.common", "depgraph.g1_structural")  # shared -> stage
    assert _refused("depgraph.ingest.markdown", "depgraph.llm")  # ingest -> graph side
    assert _refused("depgraph.config", "depgraph.files")
    assert _refused("depgraph.g0_corpus", "depgraph.ingest") is None

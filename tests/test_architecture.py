"""Import direction rules from the README ("Code layout"), checked on the source with `ast` (nothing is imported).

    cli -> pipeline / model_check -> infra -> core      config and errors are shared; errors imports nothing

A stage (pipeline/g<N>_*.py) never imports another stage; what stages share lives in the pipeline libraries
(common, depends, ingest, parity), core/ or infra/. Imports inside functions count too.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
PIPELINE_LIBS = {"common", "depends", "ingest", "parity"}
SHARED = ("depgraph.config", "depgraph.errors")


def _modules() -> dict[str, set[str]]:
    """depgraph module -> the depgraph modules it imports."""
    out: dict[str, set[str]] = {}
    for p in sorted((SRC / "depgraph").rglob("*.py")):
        parts = p.relative_to(SRC).with_suffix("").parts
        mod = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        deps: set[str] = set()
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("depgraph"):
                deps.add(n.module)
            elif isinstance(n, ast.Import):
                deps.update(a.name for a in n.names if a.name.startswith("depgraph"))
        out[mod] = deps
    return out


MODULES = _modules()


def _under(mod: str, *prefixes: str) -> bool:
    return any(mod == p or mod.startswith(p + ".") for p in prefixes)


def _allowed(mod: str) -> tuple[str, ...]:
    """Prefixes `mod` may import from (its own package is always allowed below)."""
    if mod == "depgraph.errors":
        return ()
    if mod == "depgraph.config":
        return ("depgraph.errors",)
    if _under(mod, "depgraph.core"):
        return ("depgraph.core",)
    if _under(mod, "depgraph.infra"):
        return (*SHARED, "depgraph.core", "depgraph.infra")
    if _under(mod, "depgraph.pipeline"):
        libs = tuple(f"depgraph.pipeline.{lib}" for lib in sorted(PIPELINE_LIBS))
        if mod.rsplit(".", 1)[-1] in PIPELINE_LIBS:  # a library does not depend on stages or other libraries
            return (*SHARED, "depgraph.core", "depgraph.infra", mod)
        return (*SHARED, "depgraph.core", "depgraph.infra", *libs, mod)
    if _under(mod, "depgraph.model_check"):
        return (*SHARED, "depgraph.core", "depgraph.infra", "depgraph.pipeline.common", "depgraph.pipeline.depends",
                "depgraph.model_check")  # fmt: skip
    return ("depgraph",)  # cli and the package itself


@pytest.mark.parametrize("mod", sorted(MODULES))
def test_imports_point_inwards(mod: str):
    bad = sorted(d for d in MODULES[mod] if d != mod and not _under(d, *_allowed(mod)))
    assert not bad, f"{mod} must not import {bad}"


def test_rules_see_every_layer():
    """Guard against the walk silently finding nothing (e.g. after a move)."""
    stages = [m for m in MODULES if re.fullmatch(r"depgraph\.pipeline\.g\d_\w+", m)]
    assert len(stages) == 6 and "depgraph.cli" in MODULES and "depgraph.errors" in MODULES
    assert any(_under(m, "depgraph.core") for m in MODULES) and any(_under(m, "depgraph.infra") for m in MODULES)


def test_a_violation_is_caught():
    """The rule itself: a stage importing another stage, or core importing infra, is refused."""
    assert not _under("depgraph.pipeline.g3_depends_within", *_allowed("depgraph.pipeline.g4_depends_cross"))
    assert not _under("depgraph.infra.llm", *_allowed("depgraph.core.terms"))
    assert not _under("depgraph.pipeline.common", *_allowed("depgraph.infra.llm"))
    assert not _under("depgraph.config", *_allowed("depgraph.errors"))

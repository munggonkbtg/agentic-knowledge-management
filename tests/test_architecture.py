"""Layout and import rules (docs/decisions.md #61, #62), checked on the source with `ast` (nothing is imported).

- `src/depgraph/` holds only the CLI and the six stages (g0_corpus ... g5_neo4j), plus the `core/` and `shared/`
  packages.
- core/ (config, errors, layout) is the foundation: it imports only core/. errors imports nothing; layout nothing.
- shared/ (what the stages share) never imports a stage or the CLI.
- A stage never imports another stage; only the CLI imports a stage.
- shared/ingest/ uses only core/, shared/files and itself: it knows nothing about the stages, LLM or embedding model.
- files, schemas and the markdown parser do not import the run config.
Imports inside functions count too.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "src" / "depgraph"
STAGE = re.compile(r"depgraph\.g\d_\w+")


def _module_name(p: Path) -> str:
    parts = p.relative_to(PKG.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _modules() -> dict[str, set[str]]:
    """depgraph module -> the depgraph modules it imports."""
    files = sorted(PKG.rglob("*.py"))
    names = {_module_name(p) for p in files}
    out: dict[str, set[str]] = {}
    for p in files:
        deps: set[str] = set()
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("depgraph"):
                # `from depgraph.shared import llm` imports the module depgraph.shared.llm
                for a in n.names:
                    sub = f"{n.module}.{a.name}"
                    deps.add(sub if sub in names else n.module)
            elif isinstance(n, ast.Import):
                deps.update(a.name for a in n.names if a.name.startswith("depgraph"))
        out[_module_name(p)] = deps
    return out


MODULES = _modules()


def _under(mod: str, *prefixes: str) -> bool:
    return any(mod == p or mod.startswith(p + ".") for p in prefixes)


def _refused(mod: str, dep: str) -> str | None:
    """Why `mod` may not import `dep`, or None if it may."""
    if dep == mod or dep == "depgraph":  # a name from a package counts as the package (it may re-export anything)
        return None
    if mod in ("depgraph.core.errors", "depgraph.core.layout"):
        return f"{mod} imports nothing"
    if _under(mod, "depgraph.core") and not _under(dep, "depgraph.core"):
        return "core/ imports only core/"
    if mod in ("depgraph.shared.files", "depgraph.shared.schemas", "depgraph.shared.ingest.markdown") and _under(
        dep, "depgraph.core.config"
    ):
        return "files, schemas and the markdown parser do not depend on the run config"
    ingest_ok = ("depgraph.shared.ingest", "depgraph.core", "depgraph.shared.files")
    if _under(mod, "depgraph.shared.ingest") and not _under(dep, *ingest_ok):
        return "shared/ingest/ uses only core/, shared/files and itself"
    if mod != "depgraph.cli" and dep == "depgraph.cli":
        return "nothing imports the CLI"
    if STAGE.fullmatch(dep) and mod != "depgraph.cli":
        return "only the CLI imports a stage"
    return None


@pytest.mark.parametrize("mod", sorted(MODULES))
def test_imports_follow_the_rules(mod: str):
    bad = {d: why for d in sorted(MODULES[mod]) if (why := _refused(mod, d))}
    assert not bad, f"{mod}: {bad}"


def test_top_level_is_the_cli_and_the_six_stages():
    files = sorted(p.stem for p in PKG.glob("*.py"))
    stages = [f for f in files if STAGE.fullmatch(f"depgraph.{f}")]
    assert len(stages) == 6, stages
    assert sorted(set(files) - set(stages)) == ["__init__", "cli"]
    packages = sorted(p.name for p in PKG.iterdir() if p.is_dir() and (p / "__init__.py").exists())
    assert packages == ["core", "shared"]


def test_rules_see_every_module():
    """Guard against the walk silently finding nothing (e.g. after a move)."""
    assert len([m for m in MODULES if STAGE.fullmatch(m)]) == 6
    assert {
        "depgraph.cli",
        "depgraph.core.errors",
        "depgraph.core.config",
        "depgraph.shared.llm",
        "depgraph.shared.ingest",
        "depgraph.shared.ingest.markdown",
    } <= set(MODULES)


def test_a_violation_is_caught():
    assert _refused("depgraph.g4_depends_cross", "depgraph.g3_depends_within")  # stage -> stage
    assert _refused("depgraph.shared.common", "depgraph.g1_structural")  # shared -> stage
    assert _refused("depgraph.shared.ingest.markdown", "depgraph.shared.llm")  # ingest -> graph side
    assert _refused("depgraph.core.config", "depgraph.shared.files")  # core -> shared
    assert _refused("depgraph.shared.files", "depgraph.core.config")  # low-level module -> run config
    assert _refused("depgraph.core.config", "depgraph.shared")  # core -> shared through the package
    assert _refused("depgraph.shared.ingest.corpus", "depgraph.shared")  # ingest -> anything shared re-exports
    assert _refused("depgraph.g0_corpus", "depgraph.shared.ingest") is None


def _run_file_names() -> set[str]:
    from depgraph.core.layout import RunLayout

    lay = RunLayout(Path("run"))
    props = [n for n, v in vars(RunLayout).items() if isinstance(v, property)]
    return {getattr(lay, n).name for n in props if getattr(lay, n).suffix}  # files, not the `corpus` folder


def test_run_file_names_live_only_in_layout():
    """A stage names a run file through `cfg.layout`, never as a string (core/layout.py is the contract)."""
    names = _run_file_names()
    assert {"nodes.jsonl", "embeddings.npy", "edges_depends_cross.jsonl"} <= names
    bad = []
    for p in sorted(PKG.rglob("*.py")):
        if p.name == "layout.py":
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.rsplit("/", 1)[-1] in names:
                bad.append(f"{_module_name(p)}:{n.lineno} {n.value!r}")
    assert not bad, bad


UPLOAD = PKG.parent / "depgraph_upload"


def _imports(path: Path) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            out.add(n.module)
        elif isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
    return out


@pytest.mark.parametrize("path", sorted(UPLOAD.glob("*.py")), ids=lambda p: p.name)
def test_upload_package_uses_only_core_and_shared(path: Path):
    """depgraph_upload (decision 81) runs stages as subprocesses: it never imports a stage or the CLI, and only its
    api.py may import FastAPI, so the CLI works without the server."""
    bad = sorted(
        m
        for m in _imports(path)
        if (m.startswith("depgraph.") or m == "depgraph")
        and not _under(m, "depgraph.core", "depgraph.shared")
        or (m.split(".")[0] in ("fastapi", "starlette") and path.name != "api.py")
        or _under(m, "depgraph_viz")
    )
    assert not bad, f"{path.name}: {bad}"


def test_depgraph_never_imports_the_upload_package():
    users = [p for p in sorted(PKG.rglob("*.py")) if any(_under(m, "depgraph_upload") for m in _imports(p))]
    assert not users, users
    assert len(list(UPLOAD.glob("*.py"))) >= 4  # the walk sees the package


def test_installed_packages_never_import_the_experiments():
    """experiments/upload_modes and experiments/impact are not installed (decisions 83, 84): nothing in src/ uses
    them."""
    src = PKG.parent
    users = [
        p
        for p in sorted(src.rglob("*.py"))
        if any(_under(m, "upload_modes") or _under(m, "impact") for m in _imports(p))
    ]
    assert not users, users

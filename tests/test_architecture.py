"""Layout and import rules, checked on the source with `ast` (nothing is imported).

`src/depgraph/` holds seven packages. Each may import only itself and the packages listed in ALLOWED:
- core (config, errors, run-folder layout, files, run record) is the foundation; errors and layout import nothing;
  files, schemas and the markdown parser do not import the run config.
- ingest (markdown -> corpus) and graph (schemas and pure graph logic) build on core only.
- clients (LLM, embedding model, Neo4j) build on core and graph.
- pipeline holds the `depgraph` CLI and the six stages: a stage never imports another stage, only the CLI imports a
  stage, and nothing imports the CLI.
- upload runs the stages as subprocesses, so it never imports pipeline.
- viewer may also import upload (it mounts the upload routes); nothing else imports viewer.
- Only upload/api.py and viewer/ import FastAPI, so the CLIs work without the server.
Imports inside functions count too.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "src" / "depgraph"
STAGE = re.compile(r"depgraph\.pipeline\.g\d_\w+")
PACKAGES = ["clients", "core", "graph", "ingest", "pipeline", "upload", "viewer"]
ALLOWED = {
    "core": {"core"},
    "ingest": {"core", "ingest"},
    "graph": {"core", "graph"},
    "clients": {"core", "graph", "clients"},
    "pipeline": {"core", "ingest", "graph", "clients", "pipeline"},
    "upload": {"core", "ingest", "graph", "clients", "upload"},
    "viewer": {"core", "clients", "upload", "viewer"},
}


def _module_name(p: Path) -> str:
    parts = p.relative_to(PKG.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: Path) -> set[str]:
    """Every absolute module name `path` imports (`from a import b` gives `a`)."""
    out: set[str] = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            out.add(n.module)
        elif isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
    return out


def _modules() -> dict[str, set[str]]:
    """depgraph module -> the depgraph modules it imports."""
    files = sorted(PKG.rglob("*.py"))
    names = {_module_name(p) for p in files}
    out: dict[str, set[str]] = {}
    for p in files:
        deps: set[str] = set()
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("depgraph"):
                # `from depgraph.clients import llm` imports the module depgraph.clients.llm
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


def _package(mod: str) -> str | None:
    parts = mod.split(".")
    return parts[1] if len(parts) > 1 else None


def _refused(mod: str, dep: str) -> str | None:
    """Why `mod` may not import `dep`, or None if it may."""
    if dep == mod or dep == "depgraph":  # a name from a package counts as the package (it may re-export anything)
        return None
    if mod in ("depgraph.core.errors", "depgraph.core.layout"):
        return f"{mod} imports nothing"
    if mod in ("depgraph.core.files", "depgraph.graph.schemas", "depgraph.ingest.markdown") and _under(
        dep, "depgraph.core.config"
    ):
        return "files, schemas and the markdown parser do not depend on the run config"
    own, other = _package(mod), _package(dep)
    if own in ALLOWED and other not in ALLOWED[own]:
        return f"{own}/ may import only {sorted(ALLOWED[own])}"
    if dep == "depgraph.pipeline.cli":
        return "nothing imports the CLI"
    if STAGE.fullmatch(dep) and mod != "depgraph.pipeline.cli":
        return "only the CLI imports a stage"
    return None


@pytest.mark.parametrize("mod", sorted(MODULES))
def test_imports_follow_the_rules(mod: str):
    bad = {d: why for d in sorted(MODULES[mod]) if (why := _refused(mod, d))}
    assert not bad, f"{mod}: {bad}"


def test_layout_is_the_seven_packages_and_the_six_stages():
    assert sorted(p.stem for p in PKG.glob("*.py")) == ["__init__"]
    packages = sorted(p.name for p in PKG.iterdir() if p.is_dir() and (p / "__init__.py").exists())
    assert packages == PACKAGES == sorted(ALLOWED)
    stages = [m for m in MODULES if STAGE.fullmatch(m)]
    assert len(stages) == 6, stages


def test_rules_see_every_module():
    """Guard against the walk silently finding nothing (e.g. after a move)."""
    assert {
        "depgraph.pipeline.cli",
        "depgraph.core.errors",
        "depgraph.core.config",
        "depgraph.clients.llm",
        "depgraph.ingest",
        "depgraph.ingest.markdown",
        "depgraph.upload.service",
        "depgraph.viewer.app",
    } <= set(MODULES)


def test_a_violation_is_caught():
    assert _refused("depgraph.pipeline.g4_depends_cross", "depgraph.pipeline.g3_depends_within")  # stage -> stage
    assert _refused("depgraph.pipeline.common", "depgraph.pipeline.g1_structural")  # helper -> stage
    assert _refused("depgraph.pipeline.g0_corpus", "depgraph.pipeline.cli")  # anything -> CLI
    assert _refused("depgraph.ingest.markdown", "depgraph.clients.llm")  # ingest -> clients
    assert _refused("depgraph.graph.passages", "depgraph.clients.embedding")  # graph -> clients
    assert _refused("depgraph.core.config", "depgraph.graph.schemas")  # core -> above core
    assert _refused("depgraph.core.files", "depgraph.core.config")  # low-level module -> run config
    assert _refused("depgraph.upload.service", "depgraph.pipeline.common")  # upload -> pipeline
    assert _refused("depgraph.clients.llm", "depgraph.upload.jobs")  # anything below -> upload
    assert _refused("depgraph.upload.api", "depgraph.viewer.app")  # anything -> viewer
    assert _refused("depgraph.pipeline.g0_corpus", "depgraph.ingest") is None
    assert _refused("depgraph.viewer.app", "depgraph.upload.api") is None


def test_only_the_servers_import_fastapi():
    """Only upload/api.py and viewer/ may import FastAPI, so `depgraph` and `depgraph-upload` work without it."""
    bad = [
        _module_name(p)
        for p in sorted(PKG.rglob("*.py"))
        if any(m.split(".")[0] in ("fastapi", "starlette") for m in _imports(p))
        and not (_module_name(p) == "depgraph.upload.api" or _under(_module_name(p), "depgraph.viewer"))
    ]
    assert not bad, bad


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
        if p.name == "layout.py" or _package(_module_name(p)) in ("upload", "viewer"):  # they own other files
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.rsplit("/", 1)[-1] in names:
                bad.append(f"{_module_name(p)}:{n.lineno} {n.value!r}")
    assert not bad, bad

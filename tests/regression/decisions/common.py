"""Helpers for the upload-decision cases, one test per case id.

Each case collects checks and ends with `case.done()`:
- must: behaviour the project's own documents fix; a failure fails the test.
- bug:  knowledge lost or changed without a word (Q1: counts as a defect); a failure is an xfail.
- gap:  recommended behaviour whose requirement is still open (Qn); a failure is an xfail.
The outcome of every check is appended to $QA_RESULTS (JSON lines) when that is set."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml

from conftest import BASE_CONFIG, REPO, _merge
from depgraph.core.config import load_config
from depgraph.graph.versions import load_version_records
from depgraph.upload.store import UploadRejected, docs_sha256
from regression.harness import FIXTURES, Runner, make_service

KMS = REPO.parent / "kms-dataset"
CORPORA = {"K6": KMS / "kubernetes_test", "K": KMS / "kubernetes", "E": KMS / "eips", "M": FIXTURES / "mini-commonmark"}
PODS = "concepts/workloads/pods/"
# the pages G1 refused before the fix for NEW-01
NEW_01_PAGES = (
    "tasks/configure-pod-container/security-context.md",
    "tasks/manage-kubernetes-objects/declarative-config.md",
    "tasks/manage-kubernetes-objects/imperative-command.md",
)
NEW, UPDATE = "new_knowledge", "existing_knowledge_update"


class Case:
    def __init__(self, case_id: str) -> None:
        self.id, self.rows = case_id, []  # type: ignore[var-annotated]

    def _add(self, kind: str, what: str, ok: Any, seen: Any) -> bool:
        self.rows.append({"case": self.id, "kind": kind, "check": what, "ok": bool(ok), "seen": str(seen)[:400]})
        return bool(ok)

    def must(self, what: str, ok: Any, seen: Any = "") -> bool:
        return self._add("must", what, ok, seen)

    def bug(self, what: str, ok: Any, seen: Any = "") -> bool:
        return self._add("bug", what, ok, seen)

    def gap(self, what: str, ok: Any, seen: Any = "") -> bool:
        return self._add("gap", what, ok, seen)

    def note(self, what: str, seen: Any) -> None:
        self._add("note", what, True, seen)

    def rows_out(self) -> None:
        """Write the rows to $QA_RESULTS without a verdict (for a second case measured inside one test)."""
        out = os.environ.get("QA_RESULTS")
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows)

    def done(self) -> None:
        self.rows_out()
        bad = [r for r in self.rows if not r["ok"]]
        hard = [r for r in bad if r["kind"] == "must"]
        assert not hard, "; ".join(f"{r['check']}: {r['seen']}" for r in hard)
        if bad:
            pytest.xfail(f"{self.id}: " + "; ".join(f"[{r['kind']}] {r['check']}" for r in bad))


@pytest.fixture
def case(request: pytest.FixtureRequest) -> Case:
    """The case id comes from the test name: test_vr_05_... -> VR-05."""
    m = re.match(r"test_([a-z]{2,3})_(\d\d)", request.node.name)
    assert m, request.node.name
    return Case(f"{m[1].upper()}-{m[2]}")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x] if path.exists() else []


def tree_size(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Env:
    """One upload service on a private copy of a corpus; g0 / g1 real, later stages scripted."""

    def __init__(self, base: Path, over: dict[str, Any] | None = None) -> None:
        self.base, self.root = base, base / "ds"
        raw = _merge(
            BASE_CONFIG,
            _merge(
                {
                    "dataset": {"root": str(self.root), "versions": str(self.root / "_kb" / "versions.jsonl")},
                    "scope": {"include": ["**"]},
                    "upload": {"enabled": True},
                },
                over or {},
            ),
        )
        path = base / "config" / "test.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
        self.cfg = load_config(path)
        self.runner = Runner(self.cfg)
        self.svc: Any = None

    def build(self) -> None:
        for stage, args in (("g0", ["--no-env"]), ("g1", [])):
            run = self.runner(stage, args, self.base / "x.log", None)
            assert run.exit_code == 0, f"{stage} exit {run.exit_code}"
        self.runner.calls.clear()

    def open(self) -> Env:
        self.svc = make_service(self.cfg, self.runner)
        return self

    # ------------------------------------------------------------ files

    @property
    def docs(self) -> Path:
        return self.root / "docs"

    def read(self, rel: str) -> str:
        return (self.docs / rel).read_bytes().decode("utf-8")

    # ------------------------------------------------------------ jobs

    def draft(self, files: dict[str, str | bytes], deletes: Iterable[tuple[str, str | None]] = (),
              kind: str | None = None) -> str:  # fmt: skip
        job = self.svc.create().job_id
        for dest, text in files.items():
            data = text.encode() if isinstance(text, str) else text
            f = self.svc.add_file(job, dest.rsplit("/", 1)[-1], data)
            self.svc.update_file(
                job, f.file_id, upload_as=kind or (UPDATE if (self.docs / dest).exists() else NEW), dest_path=dest
            )
        for path, repl in deletes:
            self.svc.add_delete(job, path, "qa", repl)
        return job

    def plan(self, files: dict[str, str | bytes], deletes: Iterable[tuple[str, str | None]] = (),
             kind: str | None = None) -> dict[str, Any]:  # fmt: skip
        return self.svc.plan(self.draft(files, deletes, kind)).plan

    def up(self, files: dict[str, str | bytes], deletes: Iterable[tuple[str, str | None]] = (),
           kind: str | None = None) -> Any:  # fmt: skip
        job = self.draft(files, deletes, kind)
        self.svc.plan(job)
        self.svc.commit(job, "qa")  # a person confirms the plan's reviews
        return self.svc.run(job)

    def matches(self, name: str, text: str | bytes) -> list[Any]:
        job = self.svc.create().job_id
        return self.svc.add_file(job, name, text.encode() if isinstance(text, str) else text).matches

    def depends_round(self) -> Any:
        return self.svc.run(self.svc.create_depends().job_id)

    # ------------------------------------------------------------ what the graph holds

    def nodes(self, versions: bool = False) -> dict[str, dict[str, Any]]:
        return {n["node_id"]: n for n in read_jsonl(self.cfg.layout.nodes) if versions or n["node_type"] != "Version"}

    def content(self) -> dict[str, tuple[Any, ...]]:
        """Nodes as facts: id -> (type, text, heading path); what must not depend on the order of uploads."""
        return {k: (n["node_type"], n.get("text"), tuple(n["heading_path"])) for k, n in self.nodes().items()}

    def refs(self) -> set[tuple[str, str]]:
        rows = read_jsonl(self.cfg.layout.edges_structural)
        return {(e["source"], e["target"]) for e in rows if e["edge_type"] == "REFERENCES"}

    def structural(self) -> set[tuple[str, str, str]]:
        rows = read_jsonl(self.cfg.layout.edges_structural)
        return {(e["edge_type"], e["source"], e["target"]) for e in rows}

    def search(self, text: str) -> set[str]:
        """Documents whose sections hold `text`, as the viewer's SEARCH (case-insensitive substring) would find."""
        q = text.lower()
        return {
            n["doc_id"].removeprefix(self.svc.id_prefix)
            for n in self.nodes().values()
            if q in (n.get("text") or "").lower() or any(q in h.lower() for h in n["heading_path"])
        }

    def records(self) -> list[Any]:
        return load_version_records(self.svc.kb.versions)

    def current(self, rel: str) -> list[Any]:
        return [r for r in self.records() if r.doc_id == self.svc.id_prefix + rel and r.is_current]

    def rel(self, node_id: str) -> str:
        return node_id.removeprefix(self.svc.id_prefix)

    # ------------------------------------------------------------ invariants

    def broken_invariants(self, rebuild: bool = False) -> list[str]:
        """I1 one current version per file with the file's bytes; I3 every old version readable; I6 state; I5."""
        bad = []
        files = docs_sha256(self.docs)
        cur: dict[str, list[Any]] = {}
        for r in self.records():
            if r.is_current:
                cur.setdefault(self.rel(r.doc_id), []).append(r)
            elif r.history_path and not getattr(r, "purged_at", None):
                h = self.svc.kb.history / r.history_path
                if not h.exists() or sha(h.read_bytes()) != r.content_hash:
                    bad.append(f"I3 {r.doc_id} v{r.order}")
        bad += [f"I1 {p}" for p, h in files.items() if len(cur.get(p, [])) != 1 or cur[p][0].content_hash != h]
        bad += [f"I1 ghost {p}" for p in set(cur) - set(files)]
        st = self.svc.state()
        if (st.kb_state == "in_sync") == bool(st.pending_sections):
            bad.append(f"I6 {st.kb_state} with {len(st.pending_sections)} pending")
        docs = {self.rel(n["doc_id"]) for n in self.nodes().values()}
        if docs != set(files):
            bad.append(f"I6 graph and docs/ differ: {sorted(docs ^ set(files))[:3]}")
        if rebuild:
            bad += [f"I5 {x}" for x in self.rebuild_diff()]
        return bad

    def rebuild_diff(self) -> list[str]:
        """I5: the incremental graph against one built from nothing on the same files."""
        base = self.base / "rebuild"
        shutil.rmtree(base, ignore_errors=True)
        shutil.copytree(self.root, base / "ds", ignore=shutil.ignore_patterns("_kb"))
        other = Env(base, {"dataset": {"versions": None}})
        other.build()
        a, b = self.content(), other.content()
        ver = {"HAS_VERSION", "SUPERSEDES"}
        ea = {e for e in self.structural() if e[0] not in ver}
        eb = {e for e in other.structural() if e[0] not in ver}
        return [f"node {k}" for k in sorted(set(a) ^ set(b) | {k for k in a.keys() & b.keys() if a[k] != b[k]})][:5] + [
            f"edge {e}" for e in sorted(ea ^ eb)
        ][:5]


_templates: dict[str, Path] = {}


def fresh_env(base: Path, corpus: str, edit: Callable[[Path], None] | None, over: dict[str, Any] | None) -> Env:
    if os.environ.get("CI") and not CORPORA[corpus].exists():  # locally a missing corpus stays an error
        pytest.skip(f"corpus {corpus} not found at {CORPORA[corpus]}")
    base.mkdir(parents=True, exist_ok=True)
    root = base / "ds"
    shutil.copytree(CORPORA[corpus], root, ignore=shutil.ignore_patterns("eval", ".git", "*.jsonl"))
    if edit:
        edit(root / "docs")
    env = Env(base, over)
    env.build()
    env.open().svc.init()
    return env


@pytest.fixture
def make_env(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Callable[..., Env]:
    """make_env("K6") -> Env after g0, g1 and init. `edit(docs)` changes the copy before that (no template then)."""
    count = iter(range(100))

    def make(corpus: str = "K6", edit: Callable[[Path], None] | None = None, over: dict[str, Any] | None = None) -> Env:
        base = tmp_path / f"env{next(count)}"
        if edit or over:
            return fresh_env(base, corpus, edit, over)
        if corpus not in _templates:
            _templates[corpus] = fresh_env(tmp_path_factory.mktemp(f"tpl-{corpus}"), corpus, None, None).base
        tpl = _templates[corpus]
        for name in ("ds", "output", "runs"):
            if (tpl / name).exists():
                shutil.copytree(tpl / name, base / name)
        return Env(base).open()

    return make


# ------------------------------------------------------------------ mutations (named, deterministic)


def edit_once(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new, 1)


def add_sentence(text: str, sentence: str) -> str:
    """Append a sentence to the first plain paragraph of the body."""
    fm, body = split_fm(text)
    paras = body.split("\n\n")
    i = next(i for i, p in enumerate(paras) if re.match(r"[A-Z][a-z]", p.strip()))
    paras[i] = paras[i].rstrip("\n") + " " + sentence
    return fm + "\n\n".join(paras)


def split_fm(text: str) -> tuple[str, str]:
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return (m[0], text[m.end() :]) if m else ("", text)


def set_fm(text: str, **fields: str | None) -> str:
    """Set (or with None remove) front matter lines."""
    fm, body = split_fm(text)
    lines = fm.split("\n")[1:-2] if fm else []
    for k, v in fields.items():
        lines = [x for x in lines if not x.startswith(f"{k}:")]
        if v is not None:
            lines.append(f"{k}: {v}")
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def h2_blocks(text: str) -> tuple[str, list[str]]:
    """(everything before the first level-2 heading, the level-2 blocks), headings in code fences ignored."""
    head: list[str] = []
    blocks: list[list[str]] = []
    fenced = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("## "):
            blocks.append([])
        (blocks[-1] if blocks else head).append(line)
    return "".join(head), ["".join(b) for b in blocks]


def paragraphs(text: str) -> list[str]:
    return sorted(p.strip() for p in split_fm(text)[1].split("\n\n") if p.strip())


def says(plan: dict[str, Any], *words: str) -> list[str]:
    """The plan's warnings that hold one of `words` (case ignored)."""
    return [w for w in plan["warnings"] if any(x.lower() in w.lower() for x in words)]


def asks(plan: dict[str, Any], *rules: str) -> list[str]:
    """The plan's reviews of these rules: commit is refused until a person confirms them."""
    return [r["text"] for r in plan["reviews"] if r["rule"] in rules]


def unconfirmed(env: Env, files: dict[str, str | bytes]) -> bool:
    """A commit of `files` without a reason is refused (409) and leaves docs/ as it is."""
    job, before = env.draft(files), docs_sha256(env.docs)
    env.svc.plan(job)
    e = refused(lambda: env.svc.commit(job))
    return e is not None and e.status == 409 and docs_sha256(env.docs) == before


def refused(fn: Callable[[], Any]) -> UploadRejected | None:
    try:
        fn()
    except UploadRejected as e:
        return e
    return None


def event(event_id: str) -> tuple[str, str, dict[str, Any]]:
    """(path under docs/, document text, expected.json) of a labelled incoming document; dev split only."""
    base = KMS / "kubernetes" / "eval" / "incoming_documents"
    folder = next(p for p in base.glob(f"*/*/{event_id}"))
    exp = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    assert exp["split"] == "dev", event_id
    return (
        exp["document_path_in_kb"].removeprefix("kubernetes/docs/"),
        (folder / "document.md").read_bytes().decode("utf-8"),
        exp,
    )


def dev_events() -> list[dict[str, Any]]:
    rows = read_jsonl(KMS / "kubernetes" / "eval" / "incoming_documents" / "index.jsonl")
    return [r for r in rows if r["split"] == "dev"]


def raw_links(docs: Path, rel: str, anchor: str | None = None) -> list[tuple[str, str]]:
    """Links to `rel` counted straight from the markdown of the other pages (no ingest code): [(page, href)]."""
    url = "/docs/" + re.sub(r"(/?_index)?\.md$", "", rel)
    tail = f"#{re.escape(anchor)}" if anchor else r"(?:#[\w.-]*)?"
    rx = re.compile(
        r"""[("'](?:https?://(?:www\.)?kubernetes\.io)?(""" + re.escape(url) + "/?" + tail + r""")[)"'\s]"""
    )
    out = []
    for p in sorted(docs.rglob("*.md")):
        page = p.relative_to(docs).as_posix()
        if page != rel:
            body, fenced = [], False
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                elif not fenced:
                    body.append(line)
            out += [(page, m[1]) for m in rx.finditer("\n".join(body) + "\n")]
    return out

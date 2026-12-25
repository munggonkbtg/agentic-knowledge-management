"""Purge one stored version of a document from every place this repository keeps it. `find` lists
what would go (paths, sizes, row counts; never the text); `remove` deletes it.
The service runs `remove` as the first step of a `purge` job, under the lock, and then reloads the graph."""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from depgraph.clients.embedding import CACHE_FILE, cache_key
from depgraph.core.config import Config
from depgraph.core.files import iter_jsonl, write_jsonl_ordered
from depgraph.core.layout import RunLayout
from depgraph.graph.schemas import VersionRecord
from depgraph.ingest import run_ingest
from depgraph.upload.jobs import Job
from depgraph.upload.plan import PlanFile, build_preview_dataset
from depgraph.upload.store import KBPaths, UploadRejected

NOT_REACHABLE = [
    "backups or copies outside this repository (file-system backups, synced folders, zips)",
    "the cache/ folders of other machines",
    "Neo4j's own backups and transaction logs",
    "the LLM server's own logs",
    "browsers that showed the section in the viewer",
    "git history, if anyone committed files from data/",
    "embeddings of terms G4 extracted from the version's text, and embeddings made with another embedding config",
]
MIN_LINE = 8  # shorter lines ("---", "```", "## Use") are too common to tell a cache row apart


class PurgeReport(BaseModel):
    doc_id: str
    order: int
    reason: str
    jobs: list[str]  # the jobs whose folders held the version's bytes (from its creator to its replacer)
    paths: list[str]  # files and folders removed, relative to the dataset root
    bytes: int
    llm_rows: int
    embedding_rows: int
    judgement_rows: int = 0  # rows of G3 / G4 judgement files (they quote the text)
    not_reachable: list[str] = Field(default_factory=lambda: list(NOT_REACHABLE))
    executed: bool = False


def check_purgeable(records: Sequence[VersionRecord], doc_id: str, order: int) -> VersionRecord:
    v = next((r for r in records if r.doc_id == doc_id and r.order == order), None)
    if v is None:
        raise UploadRejected(f"{doc_id} has no version {order}", status=404)
    if v.is_current:
        raise UploadRejected(
            f"version {order} of {doc_id} is the current one; upload the corrected page first, then purge this version",
            status=409,
        )
    if v.purged_at:
        raise UploadRejected(f"version {order} of {doc_id} was already purged on {v.purged_at}", status=409)
    return v


def carrier_jobs(jobs_oldest_first: Sequence[Job], v: VersionRecord, replaced_by: str) -> list[Job]:
    """Upload and DEPENDS jobs from the one that created `v` (the first job when `init` made it) to the one that
    replaced it."""
    ids = [j.job_id for j in jobs_oldest_first]
    start = ids.index(v.job_id) if v.job_id in ids else 0
    end = ids.index(replaced_by) if replaced_by in ids else len(ids) - 1
    return [j for j in jobs_oldest_first[start : end + 1] if j.kind != "purge"]


def scrub_judgements(kb: KBPaths, cfg: Config, doc_id: str, jobs: Sequence[Job], write: bool) -> int:
    """Rows about `doc_id` in the G3 / G4 files that quote or name its text, in the run folder and the snapshots of
    `jobs`; `write` removes them. Every version's rows go: a row does not say which version it judged. G5 does not
    read these files, and the next DEPENDS round writes them again. The edge files need nothing: each upload drops
    the edges of changed sections."""
    n = 0
    snapshots = [kb.job(j.job_id).snapshot for j in jobs]
    for root in [cfg.out_dir, *(s / part for s in snapshots for part in ("run", "files"))]:
        lay = RunLayout(root)
        for path in (lay.depends_within_judgements, lay.depends_within_unsure, lay.depends_cross_judgements,
                     lay.depends_cross_unsure, lay.def_use, lay.candidates):  # fmt: skip
            if not path.is_file():
                continue
            rows = list(iter_jsonl(path))
            ends = [[str(r.get(k, "")) for k in ("source", "target", "node_id")] for r in rows]
            keep = [r for r, ids in zip(rows, ends, strict=True) if not any(i.startswith(doc_id + "#") for i in ids)]
            n += len(rows) - len(keep)
            if write and len(keep) < len(rows):
                write_jsonl_ordered(path, keep)
    return n


def _size(p: Path) -> int:
    return p.stat().st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _places(kb: KBPaths, v: VersionRecord, doc_path: str, jobs: Sequence[Job], every_job: Sequence[Job]) -> list[Path]:
    out = [kb.history / v.history_path] if v.history_path else []
    for j in every_job:  # the same bytes staged by any other job (a draft, a job rolled back): no version names them
        jp = kb.job(j.job_id)
        same = [jp.incoming_file(f.file_id) for f in j.files if f.sha256 == v.content_hash]
        out += [*same, jp.preview] if same else []
    for j in jobs:
        jp = kb.job(j.job_id)
        if j.job_id == v.job_id:  # the creator: the uploaded file itself
            out += [jp.incoming_file(f.file_id) for f in j.files if f.dest_path == doc_path]
        out += [jp.preview, jp.snapshot, jp.backup]
    return [p for p in out if p.exists()]


def _sections(kb: KBPaths, work: Path, doc_id: str, doc_path: str, source: Path) -> list[str]:
    """Section texts of the version, as G0 / G1 cut them (the text the LLM prompts and G2's embeddings used)."""
    f = PlanFile(file_id="purge", dest_path=doc_path, upload_as="existing_knowledge_update", sha256="", incoming=source)
    dataset = build_preview_dataset(kb, work / "dataset", [f])
    run_ingest(dataset, work / "corpus")
    units = iter_jsonl(work / "corpus" / "units.jsonl")
    return [u["text"] for u in units if u["doc_id"] == doc_id and u["unit_type"] == "section" and u.get("text")]


def _staying_text(kb: KBPaths, cfg: Config, records: Sequence[VersionRecord], v: VersionRecord) -> str:
    """Text that stays in the knowledge base: the current corpus and every other stored version of the document."""
    parts = [str(u.get("text") or "") for u in iter_jsonl(cfg.corpus_dir / "units.jsonl")]
    for r in records:
        if r.doc_id == v.doc_id and r.order != v.order and r.history_path and not r.purged_at:
            p = kb.history / r.history_path
            if p.is_file():
                parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def _llm_keys(cache: Path, lines: set[str]) -> list[str]:
    if not lines or not (cache / "llm.sqlite").is_file():
        return []
    db = sqlite3.connect(cache / "llm.sqlite")
    try:
        out = []
        for key, req in db.execute("SELECT key, request_json FROM calls"):
            text = "\n".join(str(m.get("content", "")) for m in json.loads(req).get("messages", []))
            if any(ln in text for ln in lines):
                out.append(key)
        return out
    finally:
        db.close()


def _embedding_keys(cache: Path, keys: set[str]) -> list[str]:
    if not keys or not (cache / CACHE_FILE).is_file():
        return []
    db = sqlite3.connect(cache / CACHE_FILE)
    try:
        return [k for k in keys if db.execute("SELECT 1 FROM vectors WHERE key = ?", (k,)).fetchone()]
    finally:
        db.close()


def find(
    kb: KBPaths,
    cfg: Config,
    records: Sequence[VersionRecord],
    jobs_oldest_first: Sequence[Job],
    v: VersionRecord,
    doc_path: str,
    reason: str,
    work: Path,
) -> tuple[PurgeReport, list[Path], list[str], list[str]]:
    """(report, paths, LLM cache keys, embedding cache keys). `work` is a scratch folder (removed at the end)."""
    nxt = next((r for r in records if r.doc_id == v.doc_id and r.order == v.order + 1), None)
    ended_by = v.deleted_by_job or (nxt.job_id if nxt else None)  # a deleted last version: the delete job (117)
    jobs = carrier_jobs(jobs_oldest_first, v, ended_by or "")
    paths = list(dict.fromkeys(_places(kb, v, doc_path, jobs, jobs_oldest_first)))
    llm: list[str] = []
    emb: list[str] = []
    source = kb.history / v.history_path if v.history_path else None
    if source is not None and source.is_file():
        try:
            sections = _sections(kb, work, v.doc_id, doc_path, source)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        staying = _staying_text(kb, cfg, records, v)
        lines = {s.strip() for t in sections for s in t.splitlines() if len(s.strip()) >= MIN_LINE}
        llm = _llm_keys(cfg.paths.cache, {ln for ln in lines if ln not in staying})
        emb = _embedding_keys(cfg.paths.cache, {cache_key(cfg.embedding, t) for t in sections if t not in staying})
    report = PurgeReport(
        doc_id=v.doc_id,
        order=v.order,
        reason=reason,
        jobs=[j.job_id for j in jobs],
        paths=sorted(p.relative_to(kb.dataset_root).as_posix() for p in paths),
        bytes=sum(_size(p) for p in paths),
        llm_rows=len(llm),
        embedding_rows=len(emb),
        judgement_rows=scrub_judgements(
            kb, cfg, v.doc_id, [j for j in jobs_oldest_first if j not in jobs], write=False
        ),
    )
    return report, paths, llm, emb


def remove(cache: Path, paths: Sequence[Path], llm: Sequence[str], emb: Sequence[str]) -> None:
    # caches first: their keys are found from the files below, so a retry after a cache failure still finds them
    for name, table, keys in (("llm.sqlite", "calls", llm), (CACHE_FILE, "vectors", emb)):
        if keys:
            db = sqlite3.connect(cache / name)
            try:
                db.executemany(f"DELETE FROM {table} WHERE key = ?", [(k,) for k in keys])  # noqa: S608 - fixed names
                db.commit()
                db.execute("VACUUM")  # deleted pages would otherwise keep the text in the file
            finally:
                db.close()
    for p in paths:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)

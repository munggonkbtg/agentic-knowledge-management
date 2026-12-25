"""Dry-run of an upload: copy the dataset into `preview/dataset/` with the new
files in place, ingest it into `preview/corpus/` with the same `run_ingest` G0 uses, and compare with the run's
corpus: documents that appear or change, sections added / changed / removed, links of the new files that resolve
or not, links elsewhere that newly resolve or break, files that fall out of scope. Nothing in `docs/` is touched.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from depgraph.core.errors import SetupError
from depgraph.core.files import iter_jsonl
from depgraph.graph.schemas import UploadAs, VersionRecord
from depgraph.graph.versions import load_version_records
from depgraph.ingest import run_ingest
from depgraph.ingest.dataset import SPEC_FILE, decode, load_spec, matches
from depgraph.upload.match import Known, Library, describe, find_matches, name_key, profile
from depgraph.upload.review import Review, history_reviews, parts, update_reviews
from depgraph.upload.store import Detected, KBPaths, UploadRejected, check_destinations, detect, docs_sha256


class PlanFile(BaseModel):
    """A staged file with the uploader's settings."""

    model_config = ConfigDict(extra="forbid")

    file_id: str
    dest_path: str  # under docs/, already normalised (store.normalize_dest_path)
    upload_as: UploadAs
    sha256: str
    incoming: Path
    sensitive: dict[str, int] = Field(default_factory=dict)  # store.ContentCheck.sensitive
    base_version: int | None = None  # the version it was edited from, as the uploader says
    overridden: bool = False  # a person overrode every flagged kind with a reason


class PlanDelete(BaseModel):
    """A document to remove, with the uploader's reason and `replaced_by`."""

    model_config = ConfigDict(extra="forbid")

    dest_path: str
    reason: str
    replaced_by: str | None = None


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    unit_id: str
    href: str
    reason: str | None = None  # why it does not resolve (ingest's unresolved_links.jsonl), or what it reaches now


class SectionDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    added: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list)  # same unit_id, different content_hash
    removed: list[str] = Field(default_factory=list)

    @property
    def any(self) -> bool:
        return bool(self.added or self.changed or self.removed)


class FilePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str
    dest_path: str
    doc_id: str
    title: str | None = None
    upload_as: UploadAs
    detected_as: Detected
    unchanged: bool = False  # same bytes already at that path: skipped at commit
    same_content_at: list[str] = Field(default_factory=list)
    in_scope: bool = True  # a document of the corpus (dataset scope) and of the run (scope.include)
    out_of_scope_reason: str | None = None
    sections: SectionDiff = Field(default_factory=SectionDiff)
    links_resolved: int = 0  # REFERENCES from this document in the preview corpus
    links_unresolved: list[Link] = Field(default_factory=list)
    links_in: int = 0  # REFERENCES from other documents to this one
    warnings: list[str] = Field(default_factory=list)


class DeletePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dest_path: str
    doc_id: str
    title: str | None = None
    reason: str
    replaced_by: str | None = None
    sections_removed: list[str] = Field(default_factory=list)
    links_broken: list[Link] = Field(default_factory=list)  # links of other pages to it, unresolved afterwards
    depends_dropped: int = 0  # G3 / G4 edges with an end in it (counted by the service from the run's files)
    related_dropped: int = 0  # G2 edges with an end in it


class PlanResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corpus_fingerprint: str  # the run's corpus the preview was compared with
    docs_sha256: dict[str, str]  # docs/ at plan time; preflight refuses to commit if it changed
    preview_fingerprint: str
    files: list[FilePreview]
    documents_new: list[str]
    documents_updated: list[str]
    sections: SectionDiff  # over the whole corpus
    newly_resolved_links: list[Link]  # links of other documents that resolve once the files are in
    newly_broken_links: list[Link]  # links of other documents that stop resolving or change their target
    warnings: list[str]
    deletes: list[DeletePreview] = Field(default_factory=list)
    reviews: list[Review] = Field(default_factory=list)  # to confirm before commit; all in warnings too

    def committable(self) -> list[FilePreview]:
        return [f for f in self.files if not f.unchanged]


# ---------------------------------------------------------------- corpus reading


def _read_corpus(corpus: Path) -> dict[str, Any]:
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    units = list(iter_jsonl(corpus / "units.jsonl"))
    return {
        "manifest": manifest,
        "units": units,
        "unit_doc": {u["unit_id"]: u["doc_id"] for u in units},
        "edges": [e for e in iter_jsonl(corpus / "edges.jsonl") if e["edge_type"] == "REFERENCES"],
        "unresolved": list(iter_jsonl(corpus / "unresolved_links.jsonl"))
        if (corpus / "unresolved_links.jsonl").exists()
        else [],
        "excluded": {r["doc_id"]: r["reason"] for r in iter_jsonl(corpus / "excluded.jsonl")}
        if (corpus / "excluded.jsonl").exists()
        else {},
        # site hosts / path prefixes the link rules learned; a change moves links of every page
        "learned": {k: v for k, v in _stats_links(corpus).items() if k.startswith("learned_")},
    }


def _stats_links(corpus: Path) -> dict[str, Any]:
    p = corpus / "stats.json"
    links: dict[str, Any] = json.loads(p.read_text(encoding="utf-8")).get("links", {}) if p.exists() else {}
    return links


def section_hashes(units: Sequence[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """doc_id -> {section unit_id: content_hash}."""
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for u in units:
        if u["unit_type"] == "section":
            out[u["doc_id"]][u["unit_id"]] = u["content_hash"]
    return out


def diff_sections(old: dict[str, str], new: dict[str, str]) -> SectionDiff:
    return SectionDiff(
        added=sorted(set(new) - set(old)),
        changed=sorted(k for k in set(old) & set(new) if old[k] != new[k]),
        removed=sorted(set(old) - set(new)),
    )


def _merge(diffs: Sequence[SectionDiff]) -> SectionDiff:
    return SectionDiff(
        added=sorted(x for d in diffs for x in d.added),
        changed=sorted(x for d in diffs for x in d.changed),
        removed=sorted(x for d in diffs for x in d.removed),
    )


def _link(row: dict[str, Any]) -> Link:
    return Link(doc_id=row["doc_id"], unit_id=row["unit_id"], href=row["href"], reason=row.get("reason"))


# ---------------------------------------------------------------- preview folder


def build_preview_dataset(kb: KBPaths, target: Path, files: Sequence[PlanFile], removed: Sequence[str] = ()) -> Path:
    """A copy of the dataset (dataset.yaml, site folder, docs/) with the files at their destinations and the
    `removed` paths left out."""
    spec, _ = load_spec(kb.dataset_root)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    if (kb.dataset_root / SPEC_FILE).is_file():
        shutil.copyfile(kb.dataset_root / SPEC_FILE, target / SPEC_FILE)
    site = kb.dataset_root / spec.site_dir
    if site.is_dir():
        shutil.copytree(site, target / spec.site_dir)
    docs = kb.dataset_root / spec.docs_dir
    if docs.is_dir():
        shutil.copytree(docs, target / spec.docs_dir)
    for f in files:
        dest = target / spec.docs_dir / f.dest_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f.incoming, dest)
    for p in removed:
        (target / spec.docs_dir / p).unlink()
    return target


# ---------------------------------------------------------------- the plan


# QA-010: the way out that works, said where the hand edit is found
ADD_AS_UPDATE = (
    "add the file to this job as an update of the same path (existing_knowledge_update): it is "
    "recorded as a new version"
)


def _names(paths: list[str], most: int = 5) -> str:
    return ", ".join(paths[:most]) + (f" and {len(paths) - most} more" if len(paths) > most else "")


def hand_edited(kb: KBPaths, docs: dict[str, str], prefix: str) -> list[str]:
    """Paths in docs/ whose bytes are not those of their current version."""
    current = {r.doc_id: r.content_hash for r in load_version_records(kb.versions) if r.is_current}
    return sorted(p for p, h in docs.items() if prefix + p in current and current[prefix + p] != h)


def plan_upload(
    kb: KBPaths,
    current_corpus: Path,
    preview: Path,
    files: Sequence[PlanFile],
    scope_include: list[str] | None = None,
    deletes: Sequence[PlanDelete] = (),
) -> PlanResult:
    """Preview what committing `files` and `deletes` would do. `current_corpus` is the run's corpus
    (output/<run_id>/corpus/); `preview` the job's preview/ folder (dataset/ and corpus/ are written under it)."""
    if not files and not deletes:
        raise UploadRejected("the job has no files and no deletes")
    check_destinations(f.dest_path for f in files)
    if any(f.upload_as == "initial" for f in files):
        raise UploadRejected("upload_as must be new_knowledge or existing_knowledge_update ('initial' is for init)")
    if not (current_corpus / "manifest.json").exists():
        raise SetupError(f"STOP: no corpus in {current_corpus}; run `depgraph g0` first")
    old = _read_corpus(current_corpus)
    current = docs_sha256(kb.docs)
    known: dict[str, str] = old["manifest"]["inputs"]
    if known != current:
        differ = sorted(p for p in set(known) | set(current) if known.get(p) != current.get(p))
        raise UploadRejected(
            f"docs/ differs from the run's corpus: {_names(differ)} (edited by hand?). To drop an edit, put the "
            f"file back as it was. To keep it, run `depgraph g0`, then {ADD_AS_UPDATE}",
            status=409,
        )
    prefix: str = old["manifest"]["dataset"]["spec"]["id_prefix"]
    in_job = {f.dest_path for f in files} | {d.dest_path for d in deletes}
    edited = hand_edited(kb, current, prefix)
    drift = [p for p in edited if p not in in_job]
    if drift:  # G1 would refuse these on every upload (QA-010)
        raise UploadRejected(
            f"{_names(drift)} in docs/ no longer match their current version (edited by hand). To keep the edit, "
            f"{ADD_AS_UPDATE}. To drop it, put the file back as it was",
            status=409,
        )

    check_deletes(kb, deletes, files, current, prefix)
    _check_bases(kb, files, prefix)
    removed = [d.dest_path for d in deletes]
    collisions = {f.file_id: detect(f.dest_path, f.sha256, current) for f in files}
    for f in files:
        if f.dest_path in edited:  # docs/ has these bytes but no version does: commit them as one
            collisions[f.file_id].unchanged = False
    changed = [f for f in files if not collisions[f.file_id].unchanged]
    dataset = build_preview_dataset(kb, preview / "dataset", changed, removed)
    try:
        run_ingest(dataset, preview / "corpus")
    except SetupError as e:
        raise UploadRejected(f"the knowledge base with these files cannot be ingested: {e}") from None
    new = _read_corpus(preview / "corpus")

    old_sec, new_sec = section_hashes(old["units"]), section_hashes(new["units"])
    titles = doc_titles(new)
    uploaded = {prefix + f.dest_path for f in files} | {prefix + p for p in removed}
    library = Library.from_units(old["units"], prefix)
    records: dict[str, list[VersionRecord]] = defaultdict(list)
    for r in sorted(load_version_records(kb.versions), key=lambda r: r.order):
        records[r.doc_id].append(r)
    previews: list[FilePreview] = []
    reviews: list[Review] = []
    for f in files:
        c = collisions[f.file_id]
        doc_id = prefix + f.dest_path
        p = FilePreview(
            file_id=f.file_id,
            dest_path=f.dest_path,
            doc_id=doc_id,
            title=titles.get(doc_id),
            upload_as=f.upload_as,
            detected_as=c.detected_as,
            unchanged=c.unchanged,
            same_content_at=c.same_content_at,
        )
        if doc_id in new["excluded"]:
            p.in_scope, p.out_of_scope_reason = False, new["excluded"][doc_id]
        elif scope_include is not None and matches(f.dest_path, scope_include) is None:
            p.in_scope, p.out_of_scope_reason = False, "not in the run's scope.include"
        p.sections = diff_sections(old_sec.get(doc_id, {}), new_sec.get(doc_id, {}))
        p.links_resolved = sum(1 for e in new["edges"] if new["unit_doc"].get(e["source"]) == doc_id)
        p.links_in = sum(
            1
            for e in new["edges"]
            if new["unit_doc"].get(e["target"]) == doc_id and new["unit_doc"].get(e["source"]) != doc_id
        )
        p.links_unresolved = [_link(r) for r in new["unresolved"] if r["doc_id"] == doc_id]
        found = _reviews(kb, f, p, library, old_sec.get(doc_id, {}), records[doc_id], removed)
        p.warnings = _file_warnings(f, p) + [text for _, text in found]
        reviews += [Review(rule=rule, file_id=f.file_id, text=text) for rule, text in found]
        previews.append(p)
    twins = _twins(files, previews, library)

    def outside(rows: list[dict[str, Any]]) -> set[tuple[str, str, str, str | None]]:
        return {(r["doc_id"], r["unit_id"], r["href"], r.get("reason")) for r in rows if r["doc_id"] not in uploaded}

    def links(keys: set[tuple[str, str, str, str | None]]) -> list[Link]:
        return [Link(doc_id=d, unit_id=u, href=h, reason=r) for d, u, h, r in sorted(keys, key=str)]

    before, after = outside(old["unresolved"]), outside(new["unresolved"])
    old_docs = set(old_sec) | {u["doc_id"] for u in old["units"] if u["unit_type"] == "document"}
    all_docs = sorted(set(old_sec) | set(new_sec))
    broken = links(after - before)
    gone = [_delete_preview(d, prefix, old, old_sec, doc_titles(old), broken) for d in deletes]
    moved = _moved_links(old, new, uploaded, {prefix + p for p in removed})
    lost_targets = _moved_reviews(moved, {p.doc_id: p.file_id for p in previews}, prefix)
    reviews += twins + lost_targets
    warnings = (
        [w for p in previews for w in p.warnings]
        + [r.text for r in twins + lost_targets]
        + [
            f"{g.dest_path}: deleting it breaks {len(g.links_broken)} link(s) from other pages"
            + (f"; they could point to {g.replaced_by}" if g.replaced_by else "")
            for g in gone
            if g.links_broken
        ]
    )
    warnings += _reuse_warnings(kb, files, prefix)
    same_rules_code = old["manifest"].get("ingest_version") == new["manifest"].get("ingest_version")
    if same_rules_code and set(old["learned"]) != set(new["learned"]):  # an older corpus learned nothing yet
        before_rules, after_rules = (
            ", ".join(k.removeprefix("learned_") for k in sorted(c["learned"])) or "none" for c in (old, new)
        )
        warnings.append(
            f"the link rules learned from the pages change ({before_rules} -> {after_rules}): "
            "links on other pages may resolve differently; pin them with links.base_paths / links.site_hosts "
            "in dataset.yaml"
        )
    return PlanResult(
        corpus_fingerprint=old["manifest"]["fingerprint"],
        docs_sha256=current,
        preview_fingerprint=new["manifest"]["fingerprint"],
        files=previews,
        documents_new=sorted(p.doc_id for p in previews if p.in_scope and p.doc_id not in old_docs and not p.unchanged),
        documents_updated=sorted(p.doc_id for p in previews if p.doc_id in old_docs and not p.unchanged),
        sections=_merge([diff_sections(old_sec.get(d, {}), new_sec.get(d, {})) for d in all_docs]),
        newly_resolved_links=links(before - after),
        newly_broken_links=broken + [k for _, k in moved if k.reason and k.reason.startswith((REACHES, LEFT))],
        warnings=warnings,
        deletes=gone,
        reviews=reviews,
    )


def doc_titles(corpus: dict[str, Any]) -> dict[str, str | None]:
    return {u["doc_id"]: (u["heading_path"] or [None])[0] for u in corpus["units"] if u["unit_type"] == "document"}


def check_deletes(
    kb: KBPaths, deletes: Sequence[PlanDelete], files: Sequence[PlanFile], docs: dict[str, str], prefix: str
) -> None:
    """Refuse a delete that cannot be committed."""
    paths = [d.dest_path for d in deletes]
    twice = sorted({p for p in paths if paths.count(p) > 1})
    if twice:
        raise UploadRejected(f"{_names(twice)}: deleted twice in this job")
    written = {f.dest_path for f in files}
    current = {r.doc_id for r in load_version_records(kb.versions) if r.is_current}
    for d in deletes:
        if not d.reason.strip():
            raise UploadRejected(f"{d.dest_path}: a delete needs a reason")
        if d.dest_path not in docs:
            raise UploadRejected(f"{d.dest_path} is not in docs/; nothing to delete", status=404)
        if d.dest_path in written:
            raise UploadRejected(f"{d.dest_path}: a file of this job writes it; delete it or replace it, not both")
        if prefix + d.dest_path not in current:
            raise UploadRejected(f"{d.dest_path} has no current version (outside the scope when init ran)", status=409)
        r = d.replaced_by
        if r is not None and (r == d.dest_path or r in paths or (r not in docs and r not in written)):
            raise UploadRejected(
                f"{d.dest_path}: replaced_by {r} must be another page that is in docs/ after this job", status=409
            )


def _check_bases(kb: KBPaths, files: Sequence[PlanFile], prefix: str) -> None:
    known = {(r.doc_id, r.order) for r in load_version_records(kb.versions)}
    for f in files:
        if f.base_version is not None and (prefix + f.dest_path, f.base_version) not in known:
            raise UploadRejected(
                f"{f.dest_path} has no version {f.base_version}; base_version must be one of its versions"
            )


def _delete_preview(
    d: PlanDelete,
    prefix: str,
    old: dict[str, Any],
    old_sec: dict[str, dict[str, str]],
    titles: dict[str, str | None],
    broken: list[Link],
) -> DeletePreview:
    doc_id = prefix + d.dest_path
    into = {  # sections of other pages with a link to this one
        (old["unit_doc"][e["source"]], e["source"])
        for e in old["edges"]
        if old["unit_doc"].get(e["target"]) == doc_id and old["unit_doc"].get(e["source"]) != doc_id
    }
    return DeletePreview(
        dest_path=d.dest_path,
        doc_id=doc_id,
        title=titles.get(doc_id),
        reason=d.reason,
        replaced_by=d.replaced_by,
        sections_removed=sorted(old_sec.get(doc_id, {})),
        links_broken=[k for k in broken if (k.doc_id, k.unit_id) in into],
    )


def _reuse_warnings(kb: KBPaths, files: Sequence[PlanFile], prefix: str) -> list[str]:
    """A new file at the path of a deleted document continues its version numbers: say so."""
    last = {r.doc_id: r for r in sorted(load_version_records(kb.versions), key=lambda r: r.order)}
    out = []
    for f in files:
        r = last.get(prefix + f.dest_path)
        if r is not None and r.deleted_at:
            out.append(
                f"{f.dest_path} was deleted in job {r.deleted_by_job} (version {r.order}); "
                f"this upload becomes version {r.order + 1}"
            )
    return out


def _reviews(
    kb: KBPaths,
    f: PlanFile,
    p: FilePreview,
    library: Library,
    old_sections: dict[str, str],
    records: Sequence[VersionRecord],
    removed: Sequence[str],
) -> list[tuple[str, str]]:
    """(rule, text) of what a person confirms about one file (rules in review.py)."""
    if p.unchanged:
        return []
    text = f.incoming.read_text(encoding="utf-8")
    if p.detected_as == "new_knowledge":
        # a page this job deletes is no rival: adding the new path and deleting the old one is how to rename
        same = [x for x in p.same_content_at if x not in removed]
        if same:
            return [("R10", f"{f.dest_path}: same bytes as {', '.join(same)}; to rename a page, also delete the old "
                            "path in this job (replaced_by)")]  # fmt: skip
        found = [m for m in find_matches(f.dest_path, text, library, skip=f.dest_path) if m.path not in removed]
        likely = any(m.level == "likely" for m in found)
        if not likely and len(found) < 2:
            return []
        what = "it looks like an update of" if likely else "several pages are similar:"
        return [("R12" if len(found) > 1 else "R11",
                 f"{f.dest_path}: a new path, but {what} {' or '.join(map(describe, found))}; set that path to add "
                 "a version")]  # fmt: skip
    out: list[tuple[str, str]] = []
    if f.upload_as == "new_knowledge":
        out.append(("R8", f"{f.dest_path}: marked new_knowledge, but this page exists and would be replaced"))
    # `_intro` (text before the first heading) is in nearly every page, so it does not tell documents apart (NEW-02)
    own = {s for s in old_sections if not s.endswith("#_intro")}
    target = replace(library, docs=[k for k in library.docs if k.path == f.dest_path])
    mine = {r for m in find_matches(f.dest_path, text, target) for r in m.reasons}
    why = []
    if own and own <= set(p.sections.removed) and not mine & {"same_title", "same_headings"}:
        # section ids follow the heading path, so a new top heading renames them all: same title or headings = same doc
        why.append("keeps none of the current version's sections")
    if p.same_content_at:
        why.append(f"has the bytes of {', '.join(p.same_content_at)}")
    elif "same_title" not in mine:  # pages of one series have the same headings, but not the title of another page
        others = find_matches(f.dest_path, text, library, skip=f.dest_path)
        why += [f"looks like {describe(m)}" for m in others if m.level == "likely" and "same_title" in m.reasons]
    if why:
        out.append(("R4", f"{f.dest_path}: {' and '.join(why)}; is this the right document?"))
    stored = [kb.history / r.history_path for r in records if r.history_path and not r.purged_at]
    # decode() as ingest reads them: a page with a byte that is not UTF-8 is in the graph, so it can be updated
    versions = [parts(decode(x.read_bytes()))[0].get("version") for x in stored if x.is_file()]
    old = decode((kb.docs / f.dest_path).read_bytes())
    versions.append(parts(old)[0].get("version"))
    out += update_reviews(f.dest_path, old, text, len(p.sections.removed), len(old_sections), versions)
    if not p.in_scope and old_sections:  # e.g. `draft: true` added: no text is lost, so R3 and R4 say nothing
        out.append(("R20", f"{f.dest_path}: leaves the graph ({p.out_of_scope_reason}); all {len(old_sections)} of its "
                           "sections are removed"))  # fmt: skip
    return out + history_reviews(f.dest_path, f.sha256, f.base_version, records)


def _twins(files: Sequence[PlanFile], previews: Sequence[FilePreview], library: Library) -> list[Review]:
    """R15: a file that looks like an earlier file of the same job, unless both update pages that exist."""
    out: list[Review] = []
    rows = [(f, p) for f, p in zip(files, previews, strict=True) if not p.unchanged]
    texts = [f.incoming.read_text(encoding="utf-8") for f, _ in rows]
    known = [Known(f.dest_path, *_titled(f.dest_path, t)) for (f, _), t in zip(rows, texts, strict=True)]
    title_docs = library.title_docs + Counter(t for k in known for t in k.titles)
    name_docs = library.name_docs + Counter(k.name for k in known if k.name)
    for i, (f, p) in enumerate(rows):
        before = [j for j in range(i) if "new_knowledge" in (p.detected_as, rows[j][1].detected_as)]
        same = [rows[j][0].dest_path for j in before if rows[j][0].sha256 == f.sha256]
        lib = replace(library, docs=[known[j] for j in before], title_docs=title_docs, name_docs=name_docs)
        like = [m for m in find_matches(f.dest_path, texts[i], lib) if m.level == "likely" and m.path not in same]
        said = [f"has the same bytes as {_names(same)}"] if same else []
        said += [f"looks like another version of {' or '.join(map(describe, like))}"] if like else []
        if said:
            text = f"{f.dest_path}: {' and '.join(said)} in this job"
            out.append(Review(rule="R15", file_id=f.file_id, text=text))
    return out


def _titled(path: str, text: str) -> tuple[set[str], str, set[str]]:
    titles, headings = profile(text)
    return titles, name_key(path), headings


REACHES = "now reaches "
LEFT = "its page left the graph"


def _moved_links(
    old: dict[str, Any], new: dict[str, Any], uploaded: set[str], removed: set[str]
) -> list[tuple[str, Link]]:
    """(document reached before, link) for each link of a page outside the job that resolved and now breaks, goes to
    another page, or lost its section (it falls back to the page). Links into deleted pages are in `deletes`."""
    pairs = {(e["source"], e["target"]) for e in new["edges"]}
    now = {(e["source"], e["evidence"].get("raw_link")): e["target"] for e in new["edges"]}
    dead: dict[str, set[str]] = defaultdict(set)
    for r in new["unresolved"]:
        dead[r["unit_id"]].add(r["href"])
    out = []
    for e in old["edges"]:
        src, was = old["unit_doc"][e["source"]], old["unit_doc"][e["target"]]
        if src in uploaded or was in removed or (e["source"], e["target"]) in pairs:
            continue
        raw = str(e["evidence"].get("raw_link"))
        to = now.get((e["source"], raw))
        if to is not None and new["unit_doc"][to] == was and (to != was or e["target"] == was):
            continue  # still a section of the same page (its id changed), or the page itself
        why = None  # no longer resolves
        # a wikilink or shortcode is kept whole as raw_link; its href is the page it names
        if not any(h == raw or (raw[:2] in ("[[", "{{") and h in raw) for h in dead[e["source"]]):
            # edges of one block to one target are joined, so a link may have no edge of its own
            why = REACHES + (to or (was if (e["source"], was) in pairs else "another page"))
            if was in new["excluded"]:  # out of scope now: the link reaches no page of the graph
                why = LEFT
        out.append((was, Link(doc_id=src, unit_id=e["source"], href=raw, reason=why)))
    return out


def _moved_reviews(moved: Sequence[tuple[str, Link]], files: dict[str, str], prefix: str) -> list[Review]:
    """R18, one per uploaded page that loses links, and one for the links of every other page."""
    by_file: dict[str | None, list[Link]] = defaultdict(list)
    for was, link in moved:
        by_file[was if was in files else None].append(link)
    out = []
    for doc, links in sorted(by_file.items(), key=lambda x: x[0] or ""):
        said = [f"{k.doc_id.removeprefix(prefix)} {k.href} ({(k.reason or 'no longer resolves').replace(prefix, '')})"
                for k in links]  # fmt: skip
        what = "lose their target there" if doc else "break or change target"
        where = doc.removeprefix(prefix) if doc else "links"
        text = f"{where}: {len(links)} link(s) of other pages {what}: {_names(said, 3)}"
        out.append(Review(rule="R18", file_id=files[doc] if doc else None, text=text))
    return out


UNRESOLVED_WORDS = {  # ingest's unresolved_links.jsonl reasons, for a person
    "no_matching_file": "to pages not in the knowledge base",
    "ambiguous": "match more than one page",
    "outside_root": "point above docs/",
}


def _file_warnings(f: PlanFile, p: FilePreview) -> list[str]:
    w: list[str] = []
    if p.unchanged:
        w.append(f"{f.dest_path}: same bytes as the file in docs/; it will be skipped")
    elif f.upload_as == "existing_knowledge_update" != p.detected_as:  # the other way round is review R8
        w.append(f"{f.dest_path}: marked {f.upload_as}, but the path suggests {p.detected_as}")
    if f.sensitive:
        kinds = ", ".join(f"{k} x{n}" for k, n in sorted(f.sensitive.items()))
        if f.overridden:
            w.append(f"{f.dest_path}: flagged ({kinds}); a person overrode it with a reason")
        else:
            w.append(
                f"{f.dest_path}: looks like it holds secrets or personal data ({kinds}); remove it, or if it is a "
                f'false alarm override it with a reason: `depgraph-upload override <job_id> {f.file_id} --reason "..."`'
            )
    if p.same_content_at and p.unchanged:  # else review R10 or R4
        w.append(f"{f.dest_path}: same bytes as {', '.join(p.same_content_at)}")
    if not p.in_scope:
        w.append(f"{f.dest_path}: not a document of the graph ({p.out_of_scope_reason})")
    if p.links_unresolved:
        why = Counter(UNRESOLVED_WORDS.get(x.reason or "", x.reason or "unknown") for x in p.links_unresolved)
        detail = ", ".join(f"{n} {r}" for r, n in sorted(why.items()))
        w.append(f"{f.dest_path}: {len(p.links_unresolved)} link(s) do not resolve ({detail})")
    return w

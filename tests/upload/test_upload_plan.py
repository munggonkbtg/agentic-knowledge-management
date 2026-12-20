"""depgraph.upload.plan: the dry-run ingests a copy with the new files and compares it with the run's corpus."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from conftest import REPO
from depgraph.ingest import run_ingest
from depgraph.upload.plan import PlanFile, PlanResult, plan_upload
from depgraph.upload.store import KBPaths, UploadRejected, check_content, docs_sha256, stage_bytes

FIXTURES = REPO / "tests" / "fixtures" / "datasets"


def make_kb(tmp_path: Path, fixture: str) -> tuple[KBPaths, Path]:
    root = tmp_path / "ds"
    shutil.copytree(FIXTURES / fixture, root)
    corpus = tmp_path / "corpus"
    run_ingest(root, corpus)
    return KBPaths(dataset_root=root, versions=root / "_kb" / "versions.jsonl"), corpus


class Job:
    def __init__(self, tmp_path: Path):
        self.dir = tmp_path / "job"
        self.files: list[PlanFile] = []

    def add(self, dest: str, text: str, upload_as: str = "new_knowledge") -> Job:
        data = text.encode()
        fid = f"f{len(self.files) + 1}"
        p = self.dir / "incoming" / f"{fid}.md"
        stage_bytes(p, data)
        c = check_content(data, 100_000)
        self.files.append(
            PlanFile(
                file_id=fid, dest_path=dest, upload_as=upload_as, sha256=c.sha256, incoming=p, sensitive=c.sensitive
            )  # type: ignore[arg-type]
        )
        return self

    def plan(self, kb: KBPaths, corpus: Path, **kw: Any) -> PlanResult:
        return plan_upload(kb, corpus, self.dir / "preview", self.files, **kw)


def by_dest(res: PlanResult, dest: str):  # type: ignore[no-untyped-def]
    return next(f for f in res.files if f.dest_path == dest)


def test_new_document_with_a_link_to_an_existing_one(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    before = docs_sha256(kb.docs)
    res = (
        Job(tmp_path)
        .add("guide/scale.md", "# Scale\n\nRead [setup](setup.md) first.\n\n## Limits\n\nTen.\n")
        .plan(kb, corpus)
    )
    f = by_dest(res, "guide/scale.md")
    assert f.detected_as == "new_knowledge" and f.in_scope and f.title == "scale.md"  # no front matter
    assert f.sections.added == ["guide/scale.md#scale", "guide/scale.md#scale/limits"]
    assert f.links_resolved == 1 and f.links_unresolved == [] and f.warnings == []
    assert res.documents_new == ["guide/scale.md"] and res.documents_updated == []
    assert res.sections.added == f.sections.added and not res.sections.changed and not res.sections.removed
    assert docs_sha256(kb.docs) == before  # a plan never touches docs/
    assert (tmp_path / "job" / "preview" / "corpus" / "manifest.json").exists()


def test_update_reports_changed_added_and_removed_sections(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    # intro and Install rewritten, Configure dropped, a section added
    text = "---\ntitle: Setup\n---\n\nRewritten intro.\n\n## Install\n\nRun it.\n\n## Brand new\n\nNew part.\n"
    res = Job(tmp_path).add("guide/setup.md", text, "existing_knowledge_update").plan(kb, corpus)
    f = by_dest(res, "guide/setup.md")
    assert f.detected_as == "existing_knowledge_update"
    assert [r.rule for r in res.reviews] == ["R3", "R18"]  # most of the text goes, and #configure was linked to
    assert f.sections.added == ["guide/setup.md#brand-new"]
    assert f.sections.removed == ["guide/setup.md#configure"]
    assert "guide/setup.md#install" in f.sections.changed
    assert res.documents_updated == ["guide/setup.md"] and res.documents_new == []


def test_two_new_files_that_link_each_other(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    job = Job(tmp_path).add("ops/a.md", "# A\n\nSee [B](b.md).\n").add("ops/b.md", "# B\n\nSee [A](a.md).\n")
    res = job.plan(kb, corpus)
    assert [by_dest(res, p).links_resolved for p in ("ops/a.md", "ops/b.md")] == [1, 1]
    assert [by_dest(res, p).links_in for p in ("ops/a.md", "ops/b.md")] == [1, 1]


def test_a_new_file_fixes_a_broken_link_elsewhere(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    res = Job(tmp_path).add("guide/old.md", "# Old\n\nThe old page.\n").plan(kb, corpus)
    assert [(x.doc_id, x.href) for x in res.newly_resolved_links] == [("guide/deploy.md", "old.md")]
    assert res.newly_broken_links == []
    assert by_dest(res, "guide/old.md").links_in == 1


def test_same_bytes_same_path_is_skipped_and_elsewhere_warned(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    readme = (kb.docs / "README.md").read_text(encoding="utf-8")
    res = (
        Job(tmp_path)
        .add("README.md", readme, "existing_knowledge_update")
        .add("copy/README2.md", readme)
        .plan(kb, corpus)
    )
    same, twin = by_dest(res, "README.md"), by_dest(res, "copy/README2.md")
    assert same.unchanged and "skipped" in same.warnings[0]
    assert [f.dest_path for f in res.committable()] == ["copy/README2.md"]
    assert twin.same_content_at == ["README.md"] and any("same bytes as README.md" in w for w in twin.warnings)
    assert res.documents_updated == []


def test_upload_as_that_disagrees_with_the_path_is_a_warning(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    res = Job(tmp_path).add("guide/setup.md", "# Setup\n\nNew.\n", "new_knowledge").plan(kb, corpus)
    f = by_dest(res, "guide/setup.md")
    assert f.detected_as == "existing_knowledge_update"
    assert any("marked new_knowledge" in w for w in f.warnings)


def test_a_wrong_looking_destination_is_a_warning(tmp_path: Path):
    """decision 95: a new path that looks like a current document, and an update that keeps none of its sections."""
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    res = (
        Job(tmp_path)
        .add("guide/setup-v2.md", "---\ntitle: Setup\n---\n\nInstall the tools first.\n\n## Install\n\nRun it.\n")
        .add("guide/deploy.md", "# Monitoring\n\n## Dashboards\n\nGrafana.\n", "existing_knowledge_update")
        .add("guide/scale.md", "# Scale\n\nTen.\n")  # really new: no warning
        .plan(kb, corpus)
    )
    assert by_dest(res, "guide/setup-v2.md").warnings == [
        "guide/setup-v2.md: a new path, but it looks like an update of guide/setup.md (same file name, same title); "
        "set that path to add a version"
    ]
    assert by_dest(res, "guide/deploy.md").warnings[0] == (
        "guide/deploy.md: keeps none of the current version's sections; is this the right document?"
    )
    assert by_dest(res, "guide/scale.md").warnings == []
    kept = Job(tmp_path).add("guide/deploy.md", "# Deploy\n\nShip it.\n", "existing_knowledge_update").plan(kb, corpus)
    assert [r.rule for r in kept.reviews] == ["R3", "R18"]  # not R4: the Deploy section is still there
    old = (kb.docs / "guide/setup.md").read_text(encoding="utf-8")
    h1 = old.replace("---\n\n", "---\n# Setup\n\n", 1)  # a new top heading renames every section id
    renamed = Job(tmp_path).add("guide/setup.md", h1, "existing_knowledge_update").plan(kb, corpus)
    f = by_dest(renamed, "guide/setup.md")
    assert not set(f.sections.removed) - {"guide/setup.md#_intro", "guide/setup.md#configure", "guide/setup.md#install"}
    assert f.sections.removed and f.warnings == []  # same title and headings: the right document


def test_files_out_of_scope_are_reported(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-hugo")
    job = Job(tmp_path).add("glossary/gadget.md", "---\ntitle: Gadget\n---\n\nA gadget.\n")
    job.add("other/thing.md", "---\ntitle: Thing\n---\n\n## Part\n\nText.\n")
    res = job.plan(kb, corpus, scope_include=["concepts/**", "glossary/**"])
    gadget, thing = by_dest(res, "glossary/gadget.md"), by_dest(res, "other/thing.md")
    assert gadget.doc_id == "content/en/docs/glossary/gadget.md"
    assert not gadget.in_scope and gadget.out_of_scope_reason == "excluded:glossary/**"
    assert not thing.in_scope and thing.out_of_scope_reason == "not in the run's scope.include"
    assert res.documents_new == []


def test_sensitive_content_is_a_warning(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    res = Job(tmp_path).add("ops/keys.md", "# Keys\n\npassword: hunter2hunter2\n").plan(kb, corpus)
    assert any("secret_assignment x1" in w for w in by_dest(res, "ops/keys.md").warnings)


def test_docs_edited_by_hand_since_g0_stops_the_plan(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    (kb.docs / "guide" / "setup.md").write_text("# changed\n", encoding="utf-8")
    with pytest.raises(UploadRejected) as e:
        Job(tmp_path).add("x.md", "# X\n").plan(kb, corpus)
    assert e.value.status == 409


@pytest.mark.parametrize(
    "dests", [["a/x.md", "A/X.md"], ["guide/Setup.md"]], ids=["two-to-one-path", "case-of-existing"]
)
def test_path_conflicts_stop_the_plan(tmp_path: Path, dests: list[str]):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    job = Job(tmp_path)
    for d in dests:
        job.add(d, f"# {d}\n")
    with pytest.raises(UploadRejected) as e:
        job.plan(kb, corpus)
    assert e.value.status == 409


def test_initial_is_not_an_upload_type(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    with pytest.raises(UploadRejected, match="upload_as"):
        Job(tmp_path).add("n.md", "# N\n", "initial").plan(kb, corpus)


LINK_PAGE = (
    "# New page\n\nSee [setup](/docs/guide/setup/), [deploy](/docs/guide/deploy/), [me](/docs/guide/new-page/), "
    "[gone](/docs/no/such/page/) and [above](../../../outside.md).\n"
)


def test_unresolved_links_are_counted_by_reason_and_new_link_rules_are_warned(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    res = Job(tmp_path).add("guide/new-page.md", LINK_PAGE).plan(kb, corpus)
    f = by_dest(res, "guide/new-page.md")
    assert f.links_resolved == 3  # the /docs/ prefix is learned from the three links that reach a page
    assert sorted(x.reason for x in f.links_unresolved) == ["no_matching_file", "outside_root"]
    assert (
        "guide/new-page.md: 2 link(s) do not resolve (1 point above docs/, 1 to pages not in the knowledge base)"
        in (res.warnings)
    )
    assert any("link rules learned from the pages change (none -> base_path:docs)" in w for w in res.warnings)


def test_a_corpus_from_older_link_rules_is_not_warned_about(tmp_path: Path):
    kb, corpus = make_kb(tmp_path, "mini-commonmark")
    manifest = corpus / "manifest.json"
    m = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps({**m, "ingest_version": "ingest-v3"}), encoding="utf-8")
    res = Job(tmp_path).add("guide/new-page.md", LINK_PAGE).plan(kb, corpus)
    assert not any("link rules learned" in w for w in res.warnings)

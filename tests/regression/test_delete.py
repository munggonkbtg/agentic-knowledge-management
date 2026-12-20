"""Decision 117 (D6): delete a document inside an upload job, with an optional `replaced_by`."""

from __future__ import annotations

import json

import pytest

from depgraph.core.files import iter_jsonl
from depgraph.graph.schemas import version_id
from depgraph.upload.store import UploadRejected
from depgraph.upload.versions import load_version_records
from regression.harness import NEW_SETUP, SETUP, kb_picture

NEW = "guide/install.md"
NEW_TEXT = "# Install\n\nThe new install page.\n"


def _doc(svc, path: str) -> str:  # type: ignore[no-untyped-def]
    return svc.id_prefix + path


def _records(svc, path: str):  # type: ignore[no-untyped-def]
    return [r for r in load_version_records(svc.kb.versions) if r.doc_id == _doc(svc, path)]


def _delete_with_replacement(svc) -> str:  # type: ignore[no-untyped-def]
    job = svc.create()
    f = svc.add_file(job.job_id, "install.md", NEW_TEXT.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="new_knowledge", dest_path=NEW)
    svc.add_delete(job.job_id, SETUP, "merged into the install page", replaced_by=NEW)
    return job.job_id


def test_one_job_adds_the_replacement_and_deletes_the_old_page(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job_id = _delete_with_replacement(svc)
    plan = svc.plan(job_id).plan
    (d,) = plan["deletes"]
    assert d["dest_path"] == SETUP and d["replaced_by"] == NEW and d["sections_removed"]
    assert {link["doc_id"] for link in d["links_broken"]} == {_doc(svc, "README.md"), _doc(svc, "guide/deploy.md")}
    assert any("breaks 2 link(s)" in w and NEW in w for w in plan["warnings"])
    assert set(d["sections_removed"]) <= set(plan["sections"]["removed"])

    assert svc.run(svc.commit(job_id).job_id).status == "succeeded"
    assert not (svc.kb.docs / SETUP).exists() and (svc.kb.docs / NEW).exists()
    (v1,) = _records(svc, SETUP)
    assert not v1.is_current and v1.deleted_by_job == job_id and v1.replaced_by == NEW
    assert v1.delete_reason == "merged into the install page" and (svc.kb.history / v1.history_path).is_file()
    lay = svc.cfg.layout
    assert not [n for n in iter_jsonl(lay.nodes) if n["doc_id"] == _doc(svc, SETUP)]
    assert not [v for v in iter_jsonl(lay.versions) if v["doc_id"] == _doc(svc, SETUP)]


def test_the_plan_counts_the_depends_and_related_edges_it_drops(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job = svc.create()
    svc.add_delete(job.job_id, SETUP, "obsolete")
    setup, readme = _doc(svc, SETUP), _doc(svc, "README.md")
    lay = svc.cfg.layout
    edges = {  # one inside the page, one to another page, one elsewhere
        lay.edges_depends_within: [(f"{setup}#install", f"{setup}#configure")],
        lay.edges_related: [(f"{setup}#install", f"{readme}#x"), (f"{readme}#x", f"{readme}#y")],
    }
    for path, rows in edges.items():
        path.write_text("".join(json.dumps({"source": s, "target": t}) + "\n" for s, t in rows), encoding="utf-8")
    (d,) = svc.plan(job.job_id).plan["deletes"]
    assert f"{setup}#install" in d["sections_removed"]
    assert (d["depends_dropped"], d["related_dropped"]) == (1, 1)


def test_rollback_brings_the_page_its_record_and_the_graph_back(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    before = kb_picture(svc)
    job_id = _delete_with_replacement(svc)
    svc.plan(job_id)
    svc.run(svc.commit(job_id).job_id)
    assert svc.rollback(job_id).status == "rolled_back"
    assert kb_picture(svc) == before


def test_a_later_upload_to_the_path_continues_the_numbering(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job = svc.create()
    svc.add_delete(job.job_id, SETUP, "obsolete")
    svc.plan(job.job_id)
    svc.run(svc.commit(job.job_id).job_id)  # a job with only a delete

    again = svc.create()
    f = svc.add_file(again.job_id, "setup.md", NEW_SETUP.encode())
    svc.update_file(again.job_id, f.file_id, upload_as="new_knowledge", dest_path=SETUP)
    plan = svc.plan(again.job_id).plan
    assert any(f"deleted in job {job.job_id} (version 1); this upload becomes version 2" in w for w in plan["warnings"])
    svc.run(svc.commit(again.job_id).job_id)
    got = [(r.order, r.is_current, bool(r.deleted_at)) for r in _records(svc, SETUP)]
    assert got == [(1, False, True), (2, True, False)]
    sup = {
        (e["source"], e["target"]) for e in iter_jsonl(svc.cfg.layout.edges_version) if e["edge_type"] == "SUPERSEDES"
    }
    assert (version_id(_doc(svc, SETUP), 2), version_id(_doc(svc, SETUP), 1)) in sup  # history reads through it


def test_every_version_of_a_deleted_page_can_be_purged_and_the_delete_becomes_final(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job = svc.create()
    svc.add_delete(job.job_id, SETUP, "obsolete")
    svc.plan(job.job_id)
    svc.run(svc.commit(job.job_id).job_id)
    report = svc.purge(SETUP, 1, "held personal data")
    assert job.job_id in report.jobs  # the delete job's backup holds the page
    svc.purge(SETUP, 1, "held personal data", execute=True)
    with pytest.raises(UploadRejected, match="purged"):
        svc.check_rollback(job.job_id)


@pytest.mark.parametrize(
    ("path", "reason", "replaced_by", "match"),
    [
        (SETUP, " ", None, "needs a reason"),
        ("guide/none.md", "x", None, "not in docs/"),
        (SETUP, "x", SETUP, "replaced_by"),
        (SETUP, "x", "guide/none.md", "replaced_by"),
    ],
)
def test_a_delete_that_cannot_be_committed_is_refused(upload_env, path, reason, replaced_by, match):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job = svc.create()
    with pytest.raises(UploadRejected, match=match):
        svc.add_delete(job.job_id, path, reason, replaced_by)
        svc.plan(job.job_id)


def test_a_page_cannot_be_written_and_deleted_in_one_job(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    job = svc.create()
    f = svc.add_file(job.job_id, "setup.md", NEW_SETUP.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    svc.add_delete(job.job_id, SETUP, "x")
    with pytest.raises(UploadRejected, match="delete it or replace it, not both"):
        svc.plan(job.job_id)
    with pytest.raises(UploadRejected, match="already deleted"):
        svc.add_delete(job.job_id, SETUP, "again")
    svc.remove_delete(job.job_id, SETUP)
    assert svc.job(job.job_id).deletes == []


def test_delete_from_the_cli(upload_env, capsys):  # type: ignore[no-untyped-def]
    from depgraph.upload.cli import main as upload_main

    svc, _ = upload_env
    job = svc.create()
    code = upload_main(["--config", str(svc.cfg.config_file), "delete", job.job_id, SETUP, "--reason", "obsolete",
                        "--replaced-by", "README.md"])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["deletes"] == [{"dest_path": SETUP, "reason": "obsolete", "replaced_by": "README.md"}]

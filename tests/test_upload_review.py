"""Decision 120: what a person confirms before a commit, and the base version of an update."""

# ruff: noqa: F811 - `env` is a fixture imported from test_upload_service and used as a test argument

from __future__ import annotations

from typing import Any

import pytest

from depgraph.shared.versions import load_version_records
from depgraph_upload.review import lost_share, negated
from depgraph_upload.store import UploadRejected, docs_sha256
from test_upload_service import SETUP, env, no_tokenizers  # noqa: F401 - fixtures

NEW, UPDATE = "new_knowledge", "existing_knowledge_update"


def planned(svc: Any, files: dict[str, str], base: int | None = None, deletes: tuple[tuple[str, str], ...] = (),
            kind: str | None = None) -> Any:  # fmt: skip
    job = svc.create().job_id
    for dest, text in files.items():
        f = svc.add_file(job, dest.rsplit("/", 1)[-1], text.encode())
        as_ = kind or (UPDATE if (svc.kb.docs / dest).exists() else NEW)
        svc.update_file(job, f.file_id, upload_as=as_, dest_path=dest, base_version=base)
    for path, by in deletes:
        svc.add_delete(job, path, "renamed", by)
    return svc.plan(job)


def rules(job: Any) -> list[str]:
    assert {r["text"] for r in job.plan["reviews"]} <= set(job.plan["warnings"])
    return [r["rule"] for r in job.plan["reviews"]]


def up(svc: Any, text: str, base: int | None = None) -> None:
    svc.run(svc.commit(planned(svc, {SETUP: text}, base).job_id, "test").job_id)


def test_a_small_edit_needs_no_confirmation_and_no_base(env):
    svc, _ = env
    job = planned(svc, {SETUP: (svc.kb.docs / SETUP).read_text() + "\nOne more line.\n"})
    assert rules(job) == []
    assert svc.run(svc.commit(job.job_id).job_id).status == "succeeded"


def test_base_version_is_asked_once_there_is_work_to_lose(env):
    svc, _ = env
    v1 = (svc.kb.docs / SETUP).read_text()
    up(svc, v1 + "\nWork of A.\n")
    b = v1 + "\nWork of B.\n"
    assert rules(planned(svc, {SETUP: b})) == ["R6"]  # not said
    stale = planned(svc, {SETUP: b}, base=1)
    assert rules(stale) == ["R6"] and "based on version 1" in stale.plan["warnings"][0]
    assert rules(planned(svc, {SETUP: b}, base=2)) == []
    with pytest.raises(UploadRejected, match="no version 7"):
        planned(svc, {SETUP: b}, base=7)
    before = docs_sha256(svc.kb.docs)
    for reason in (None, "  "):
        with pytest.raises(UploadRejected, match="confirm") as e:
            svc.commit(stale.job_id, reason)
        assert e.value.status == 409
    assert docs_sha256(svc.kb.docs) == before and svc.job(stale.job_id).status == "planned"  # can still be confirmed
    svc.run(svc.commit(stale.job_id, "A agreed").job_id)
    last = max((r for r in load_version_records(svc.kb.versions) if r.doc_id == SETUP), key=lambda r: r.order)
    assert last.order == 3 and last.note.startswith("confirmed (R6, ") and last.note.endswith("A agreed")


def test_an_older_version_comes_back_only_when_confirmed(env):
    svc, _ = env
    v1 = (svc.kb.docs / SETUP).read_text()
    up(svc, v1 + "\nNew line.\n")
    job = planned(svc, {SETUP: v1})
    assert rules(job) == ["R5"] and "version 1" in job.plan["warnings"][0]


def test_a_new_target_path_drops_the_base_of_the_old_one(env):
    svc, _ = env
    job = svc.create().job_id
    f = svc.add_file(job, "x.md", b"# X\n\nText.\n").file_id
    assert svc.update_file(job, f, dest_path=SETUP, base_version=1).base_version == 1
    assert svc.update_file(job, f, dest_path=SETUP).base_version == 1
    assert svc.update_file(job, f, dest_path="x.md").base_version is None


@pytest.mark.parametrize(
    ("old", "new", "want"),
    [
        ("version: '2.0'", "version: '1.10'", ["R7"]),
        ("version: '1.9'", "version: '1.10'", []),
        ("version: '1.0'", "version: '1.0'", ["R7"]),  # same number, other text
        ("date: 2026-02-01", "date: 2026-01-31", ["R7"]),
        ("status: Final", "status: Draft", ["R7"]),
        ("status: Draft", "status: Final", []),
        ("owner: a", "owner: b", []),
    ],
)
def test_front_matter_that_goes_back(env, old, new, want):
    svc, _ = env
    page = (svc.kb.docs / SETUP).read_text().replace("---\n", "---\nX\n", 1)
    up(svc, page.replace("X", old, 1))
    assert rules(planned(svc, {SETUP: page.replace("X", new, 1) + "\nMore.\n"}, base=2)) == want


def test_metadata_only_is_named_without_its_values(env):
    svc, _ = env
    page = (svc.kb.docs / SETUP).read_text()
    job = planned(svc, {SETUP: page.replace("---\n", "---\nowner: somebody\n", 1)})
    assert rules(job) == ["R19"] and "owner" in job.plan["warnings"][0] and "somebody" not in str(job.plan)


def test_new_paths(env):
    svc, _ = env
    page = (svc.kb.docs / SETUP).read_text()
    assert rules(planned(svc, {"guide/install.md": page})) == ["R10"]
    assert rules(planned(svc, {"guide/setup-v2.md": page + "\nMore.\n"})) == ["R11"]
    assert rules(planned(svc, {SETUP: page + "\nMore.\n"}, kind=NEW)) == ["R8"]
    rename = planned(svc, {"guide/install.md": page}, deletes=((SETUP, "guide/install.md"),))
    assert rules(rename) == []  # its broken links are listed with the delete, which has its own reason


def test_the_file_of_another_page(env):
    svc, _ = env
    page = (svc.kb.docs / SETUP).read_text()
    deploy = (svc.kb.docs / "guide/deploy.md").read_text()
    same = planned(svc, {SETUP: deploy})
    assert "R4" in rules(same) and "has the bytes of guide/deploy.md" in str(same.plan["reviews"])
    titled = page.replace("title: Setup", "title: Fresh name", 1)
    assert rules(planned(svc, {SETUP: titled + "\nMore.\n"})) == []  # a new title alone is an ordinary edit


def test_two_links_of_one_block_that_lose_their_sections_are_both_reported(env):
    """Ingest joins the links of a block to one target, so the second has no edge of its own afterwards."""
    svc, _ = env
    page = "# Guide\n\n## One\n\nFirst part text.\n\n## Two\n\nSecond part text.\n\n## Three\n\nThird part text here.\n"
    svc.run(
        svc.commit(planned(svc, {"g.md": page, "from.md": "# From\n\n[a](g.md#one) [b](g.md#two).\n"}).job_id).job_id
    )
    job = planned(svc, {"g.md": page.replace("## One", "## Uno").replace("## Two", "## Dos")})
    assert rules(job) == ["R18"]
    assert {k["href"] for k in job.plan["newly_broken_links"]} == {"g.md#one", "g.md#two"}


def test_two_versions_of_one_page_in_a_job(env):
    svc, _ = env
    page = "---\ntitle: Log retention\n---\n\nKeep logs for 30 days.\n"
    job = planned(svc, {"retention.md": page, "copy.md": page, "retention-v2.md": page.replace("30", "60")})
    assert rules(job) == ["R15", "R15"]
    other = "---\ntitle: Backups\n---\n\nEvery night.\n"
    assert rules(planned(svc, {"a/overview.md": page, "b/overview.md": other})) == []  # a shared file name only


def test_lost_share_and_negation():
    assert lost_share("a b c d", "d c b a x") == 0  # moved is not lost
    assert lost_share("a b c d", "a b") == 0.5
    assert lost_share("ระบบทำงาน", "ระบบ") > 0.3  # Thai: no spaces between words
    assert negated("You must do it.\nSame.", "You must not do it.\nSame.") == 1
    assert negated("It cannot run.", "It can run.") == 1 and negated("ต้องลบ", "ต้องไม่ลบ") == 1
    assert negated("It is not on.", "It isn't on.") == 0 and negated("A b.", "A c.") == 0

"""depgraph.upload.store and .versions: names, content checks, collisions, commit with backup/history, restore."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import REPO
from depgraph.graph.versions import load_version_records
from depgraph.ingest import run_ingest
from depgraph.upload import store
from depgraph.upload.store import (
    CommitItem,
    KBPaths,
    UploadRejected,
    backup_file,
    check_content,
    check_not_nested,
    commit_files,
    detect,
    docs_sha256,
    normalize_dest_path,
    normalize_filename,
    restore_file,
    restore_files,
)
from depgraph.upload.versions import VersionChange, add_versions, init
from regression.test_pii_scanner import fake_thai_id

FIXTURES = REPO / "tests" / "fixtures" / "datasets"
NOW = "2026-12-09T03:40:00+00:00"


@pytest.fixture
def kb(tmp_path: Path) -> KBPaths:
    root = tmp_path / "ds"
    shutil.copytree(FIXTURES / "mini-commonmark", root)
    return KBPaths(dataset_root=root, versions=root / "_kb" / "versions.jsonl")


def staged(tmp_path: Path, name: str, data: bytes) -> tuple[Path, str]:
    p = tmp_path / "incoming" / name
    store.stage_bytes(p, data)
    return p, check_content(data, 10_000).sha256


# ---------------------------------------------------------------- names


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("guide.md", "guide.md"),
        ("C:\\Users\\me\\notes.md", "notes.md"),
        ("a/b/คู่มือ.md", "คู่มือ.md"),
        ("cafe\u0301.md", "caf\u00e9.md"),  # NFC: a decomposed name equals the composed one
    ],
)
def test_file_names_keep_only_the_base_name(name: str, expected: str):
    assert normalize_filename(name) == expected


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("notes.txt", 415),
        (".md", 415),
        ("CON.md", 422),
        ("lpt1.notes.md", 422),
        ("a<b.md", 422),
        ("tab\there.md", 422),
        ("x" * 201 + ".md", 422),
    ],
)
def test_bad_file_names(name: str, status: int):
    with pytest.raises(UploadRejected) as e:
        normalize_filename(name)
    assert e.value.status == status


@pytest.mark.parametrize(
    "path",
    [
        "../escape.md",
        "guide/../../x.md",
        "/abs.md",
        "C:/abs.md",
        "guide\\win.md",
        "guide//x.md",
        "dir./x.md",
        "dir /x.md",
        " guide/new/page.md ",  # D7: refused, no longer trimmed
        "guide/ new/page.md",
        "guide/new/page.md\t",
    ],
)
def test_path_traversal_and_bad_paths_are_refused(path: str):
    with pytest.raises(UploadRejected):
        normalize_dest_path(path)


def test_good_dest_path():
    assert normalize_dest_path("guide/new page/my page.md") == "guide/new page/my page.md"  # spaces inside stay


# ---------------------------------------------------------------- content


def test_good_content():
    ok = check_content("\ufeff# Title\n\nสวัสดี\n".encode(), 1000)
    assert ok.size > 0 and len(ok.sha256) == 64 and ok.sensitive == {}
    check_content(b"# PDF\n\nA file starts with `%PDF-1.4`.\n", 1000)  # a page about PDF is fine


@pytest.mark.parametrize(
    ("data", "limit", "status"),
    [
        (b"# t\n" * 100, 50, 413),  # too large
        ("# t\n".encode("utf-16"), 1000, 415),  # not UTF-8
        (b"# a\x00b", 1000, 415),  # a NUL byte
        (b"  \n", 1000, 422),  # blank
        (b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\n", 1000, 415),  # an all-ASCII PDF (FM-02)
        (b"\xef\xbb\xbf\n%PDF-1.4\n", 1000, 415),  # the same after a BOM
    ],
)
def test_bad_content_is_refused(data: bytes, limit: int, status: int):
    with pytest.raises(UploadRejected) as e:
        check_content(data, limit)
    assert e.value.status == status


def test_sensitive_patterns_are_counted_not_returned():
    text = "api_key = abcdef1234567890\ncontact: someone@example.com\n-----BEGIN RSA PRIVATE KEY-----\n"
    found = check_content(text.encode(), 1000).sensitive
    assert found == {"secret_assignment": 1, "email_address": 1, "private_key": 1}


def _bad_checksum(seed: int) -> str:
    good = fake_thai_id(seed)
    return good[:12] + str((int(good[12]) + 1) % 10)


TID = fake_thai_id(3)  # built from the checksum formula at run time: no real ID in the repository


def test_thai_national_id_needs_a_valid_checksum():
    dashed = f"{TID[0]}-{TID[1:5]}-{TID[5:10]}-{TID[10:12]}-{TID[12]}"
    assert store.thai_id_checksum_ok(TID) and store.thai_id_checksum_ok(dashed)
    text = f"id {TID}, timestamp {_bad_checksum(4)}, order {_bad_checksum(5)}\n"
    assert check_content(text.encode(), 1000).sensitive == {"thai_national_id": 1}


def test_sensitive_patterns_find_matches_touching_thai_text():
    # Thai is written without spaces; a Thai letter must not hide the match (it is a word character to `\b`)
    text = f"ติดต่อjohn@example.comครับ เลขบัตร{TID}ค่ะ รหัสpassword=abcdef1234567890\n"
    found = check_content(text.encode(), 1000).sensitive
    assert found == {"email_address": 1, "thai_national_id": 1, "secret_assignment": 1}


# ---------------------------------------------------------------- collisions


def test_detect_new_update_unchanged_and_twins():
    current = {"README.md": "h1", "guide/setup.md": "h2"}
    assert detect("guide/new.md", "h9", current).detected_as == "new_knowledge"
    up = detect("guide/setup.md", "h9", current)
    assert up.detected_as == "existing_knowledge_update" and not up.unchanged and up.existing_path == "guide/setup.md"
    assert detect("guide/setup.md", "h2", current).unchanged
    twin = detect("guide/copy.md", "h1", current)
    assert twin.detected_as == "new_knowledge" and twin.same_content_at == ["README.md"]


def test_case_only_difference_is_a_conflict():
    with pytest.raises(UploadRejected) as e:
        detect("Guide/Setup.md", "h", {"guide/setup.md": "h2"})
    assert e.value.status == 409


def test_two_files_to_one_path_are_refused():
    with pytest.raises(UploadRejected, match="same path"):
        store.check_destinations(["a/b.md", "A/B.md"])


# ---------------------------------------------------------------- commit and restore


def test_commit_new_and_update_then_restore_gives_back_docs(kb: KBPaths, tmp_path: Path):
    before = docs_sha256(kb.docs)
    new_src, new_sha = staged(tmp_path, "n.md", b"# New page\n\nText.\n")
    upd_src, upd_sha = staged(tmp_path, "u.md", b"# Setup\n\nChanged.\n")
    backup = tmp_path / "job" / "backup"
    res = commit_files(
        kb,
        backup,
        [
            CommitItem(dest_path="guide/extra/new.md", source=new_src, sha256=new_sha),
            CommitItem(dest_path="guide/setup.md", source=upd_src, sha256=upd_sha, previous_order=1),
        ],
        NOW,
    )
    assert sorted(res.written) == ["guide/extra/new.md", "guide/setup.md"]
    hist = res.history_paths["guide/setup.md"]
    assert hist.startswith("guide/setup.md/v0001__20261209T034000Z__") and hist.endswith(".md")
    assert (kb.history / hist).read_bytes() == (FIXTURES / "mini-commonmark/docs/guide/setup.md").read_bytes()
    after = docs_sha256(kb.docs)
    assert after["guide/setup.md"] == upd_sha and after["guide/extra/new.md"] == new_sha

    restore_files(kb, backup)
    assert docs_sha256(kb.docs) == before
    assert not (kb.docs / "guide" / "extra").exists()  # folders the commit made are gone too
    assert not (kb.history / hist).exists()
    restore_files(kb, backup)  # idempotent
    assert docs_sha256(kb.docs) == before


def test_commit_that_fails_midway_is_undone(kb: KBPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    before = docs_sha256(kb.docs)
    a, sa = staged(tmp_path, "a.md", b"# A\n")
    b, sb = staged(tmp_path, "b.md", b"# B\n")
    real = store._copy_atomic
    calls = {"n": 0}

    def flaky(src: Path, target: Path) -> None:
        if target.parent.name == "guide" and target.name == "deploy.md" and src == b:
            raise OSError("disk full")
        calls["n"] += 1
        real(src, target)

    monkeypatch.setattr(store, "_copy_atomic", flaky)
    with pytest.raises(OSError, match="disk full"):
        commit_files(
            kb,
            tmp_path / "backup",
            [
                CommitItem(dest_path="guide/setup.md", source=a, sha256=sa, previous_order=1),
                CommitItem(dest_path="guide/deploy.md", source=b, sha256=sb, previous_order=1),
            ],
            NOW,
        )
    assert calls["n"] > 0  # the first file was written before the failure
    assert docs_sha256(kb.docs) == before
    assert not any(kb.history.rglob("*.md"))


def test_staged_file_changed_after_check_is_refused(kb: KBPaths, tmp_path: Path):
    src, sha = staged(tmp_path, "a.md", b"# A\n")
    src.write_bytes(b"# tampered\n")
    before = docs_sha256(kb.docs)
    with pytest.raises(UploadRejected, match="changed after"):
        commit_files(kb, tmp_path / "backup", [CommitItem(dest_path="new.md", source=src, sha256=sha)], NOW)
    assert docs_sha256(kb.docs) == before


def test_backup_and_restore_of_kb_files(tmp_path: Path):
    backup = tmp_path / "backup"
    existing, missing = tmp_path / "versions.jsonl", tmp_path / "state.json"
    existing.write_text("old\n", encoding="utf-8")
    backup_file(backup, "versions.jsonl", existing)
    backup_file(backup, "state.json", missing)
    existing.write_text("new\n", encoding="utf-8")
    backup_file(backup, "versions.jsonl", existing)  # the first copy is kept
    missing.write_text("{}", encoding="utf-8")
    restore_file(backup, "versions.jsonl", existing)
    restore_file(backup, "state.json", missing)
    assert existing.read_text(encoding="utf-8") == "old\n" and not missing.exists()


# ---------------------------------------------------------------- versions file


def test_init_then_add_versions(kb: KBPaths, tmp_path: Path):
    corpus = tmp_path / "corpus"
    run_ingest(kb.dataset_root, corpus)
    assert init(kb, corpus, NOW) == 3
    records = load_version_records(kb.versions)
    assert {r.doc_id for r in records} == {"README.md", "guide/deploy.md", "guide/setup.md"}
    assert all(r.order == 1 and r.is_current and r.upload_as == "initial" for r in records)
    with pytest.raises(UploadRejected, match="already has versions"):
        init(kb, corpus, NOW)

    changes = [
        VersionChange(
            doc_id="guide/setup.md", title=["Setup"], content_hash="x" * 64, upload_as="existing_knowledge_update",
            detected_as="existing_knowledge_update", previous_history_path="guide/setup.md/v0001__x__y.md",
            sections_changed=["guide/setup.md#setup"],
        ),
        VersionChange(
            doc_id="guide/new.md", title=["New"], content_hash="y" * 64, upload_as="new_knowledge",
            detected_as="new_knowledge",
        ),
    ]  # fmt: skip
    after = add_versions(records, changes, "job-1", NOW)
    setup = [r for r in after if r.doc_id == "guide/setup.md"]
    assert [(r.order, r.is_current, r.history_path) for r in setup] == [
        (1, False, "guide/setup.md/v0001__x__y.md"),
        (2, True, None),
    ]
    assert setup[1].job_id == "job-1" and setup[1].sections_changed == ["guide/setup.md#setup"]
    assert [(r.order, r.is_current) for r in after if r.doc_id == "guide/new.md"] == [(1, True)]
    from depgraph.upload.versions import write_records

    write_records(kb.versions, after)
    assert len(load_version_records(kb.versions)) == 5  # the file reads back with G1's reader


def test_init_refuses_a_stale_corpus(kb: KBPaths, tmp_path: Path):
    corpus = tmp_path / "corpus"
    run_ingest(kb.dataset_root, corpus)
    (kb.docs / "guide" / "setup.md").write_text("# edited by hand\n", encoding="utf-8")
    with pytest.raises(Exception, match="run `depgraph g0` first"):
        init(kb, corpus, NOW)
    assert not kb.versions.exists()


def test_update_without_history_path_is_refused(kb: KBPaths, tmp_path: Path):
    corpus = tmp_path / "corpus"
    run_ingest(kb.dataset_root, corpus)
    init(kb, corpus, NOW)
    change = VersionChange(
        doc_id="README.md", title=["R"], content_hash="z" * 64, upload_as="existing_knowledge_update",
        detected_as="existing_knowledge_update",
    )  # fmt: skip
    with pytest.raises(UploadRejected, match="history path"):
        add_versions(load_version_records(kb.versions), [change], "j", NOW)
    assert json.loads(kb.versions.read_text(encoding="utf-8").splitlines()[0])["order"] == 1


def test_a_path_that_repeats_the_docs_folder_is_refused(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    (docs / "guide").mkdir(parents=True)
    with pytest.raises(UploadRejected, match="already relative to docs/; write 'guide/a.md'"):
        check_not_nested("docs/guide/a.md", docs, "docs")  # would land in docs/docs/guide/a.md
    with pytest.raises(UploadRejected, match="write 'a.md'"):
        check_not_nested("Docs/a.md", docs, "docs")  # letter case does not matter on macOS / Windows
    check_not_nested("guide/a.md", docs, "docs")
    check_not_nested("api/docs/a.md", docs, "docs")  # a new sub-folder named docs is allowed
    check_not_nested("docs.md", docs, "docs")  # a file named like the folder is fine
    (docs / "docs").mkdir()
    check_not_nested("docs/a.md", docs, "docs")  # a real docs/docs/ folder is kept

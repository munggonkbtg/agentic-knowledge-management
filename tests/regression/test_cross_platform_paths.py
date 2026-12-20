"""B4: NFC / NFD file names, names that differ only in case, CRLF / BOM (development on Windows, runs on macOS)."""

from __future__ import annotations

import unicodedata

import pytest

from depgraph.graph.versions import load_version_records
from depgraph.upload.store import UploadRejected, detect
from regression.harness import make_service, queue_upload

CAFE_NFC = unicodedata.normalize("NFC", "guide/café.md")
CAFE_NFD = unicodedata.normalize("NFD", "guide/café.md")
TEXT = "# Café\n\nAbout the café, with enough words to count.\n"


@pytest.fixture
def nfd_env(upload_env):  # type: ignore[no-untyped-def]
    """A page whose file name is NFD (as written by old macOS HFS+, or unzipped from it) already in docs/ and in
    the versions file."""
    svc, runner = upload_env
    (svc.kb.docs / "guide" / unicodedata.normalize("NFD", "café.md")).write_bytes(TEXT.encode())
    assert runner("g0", ["--no-env"], svc.kb.kb / "g0.log", None).exit_code == 0
    svc.kb.versions.unlink()
    svc2 = make_service(svc.cfg, runner)
    svc2.init()
    return svc2, runner


def test_the_nfd_page_gets_an_nfd_doc_id(nfd_env):  # type: ignore[no-untyped-def]
    svc, _ = nfd_env
    ids = {r.doc_id for r in load_version_records(svc.kb.versions)}
    assert CAFE_NFD in ids and CAFE_NFC not in ids


@pytest.mark.xfail(strict=True, reason="QA-013")
def test_an_nfd_named_page_can_be_updated(nfd_env):  # type: ignore[no-untyped-def]
    svc, _ = nfd_env
    job_id = queue_upload(svc, {CAFE_NFD: (TEXT + "\nMore.\n", "existing_knowledge_update")})
    assert svc.run(job_id).status == "succeeded"


def test_an_nfd_named_page_is_refused_with_a_letter_case_message(nfd_env):  # type: ignore[no-untyped-def]
    """Evidence for QA-013: dest_path is always normalised to NFC, so the NFD page can never be targeted; the
    refusal says the paths differ "only in letter case" and tells the user to upload to the path it just refused."""
    svc, _ = nfd_env
    with pytest.raises(UploadRejected) as e:
        queue_upload(svc, {CAFE_NFD: (TEXT + "\nMore.\n", "existing_knowledge_update")})
    assert "only in letter case" in str(e.value) and e.value.status == 409


@pytest.mark.xfail(strict=True, reason="QA-014")
def test_case_twins_already_in_docs_can_still_be_updated():  # type: ignore[no-untyped-def]
    """`README.md` and `readme.md` both in docs/ (made on a case-sensitive volume, or by git on Linux). Correct:
    each can be updated at its own exact path."""
    current = {"README.md": "a" * 64, "readme.md": "b" * 64}
    assert detect("README.md", "c" * 64, current).existing_path == "README.md"


def test_case_twins_already_in_docs_block_both_pages():  # type: ignore[no-untyped-def]
    current = {"README.md": "a" * 64, "readme.md": "b" * 64}
    for p in current:
        with pytest.raises(UploadRejected, match="only in letter case"):
            detect(p, "c" * 64, current)


def test_crlf_copy_of_the_same_text_is_a_new_version_with_no_section_change(upload_env):  # type: ignore[no-untyped-def]
    """Raw bytes decide "unchanged", normalised text decides sections: a CRLF/BOM re-save makes version 2 with an
    empty section diff. Recorded, not a defect (bytes did change)."""
    svc, _ = upload_env
    path = "guide/setup.md"
    crlf = b"\xef\xbb\xbf" + (svc.kb.docs / path).read_bytes().replace(b"\n", b"\r\n")
    job_id = queue_upload(svc, {path: (crlf.decode("utf-8"), "existing_knowledge_update")})
    plan = svc.job(job_id).plan["files"][0]  # type: ignore[index]
    assert plan["unchanged"] is False and plan["sections"] == {"added": [], "changed": [], "removed": []}

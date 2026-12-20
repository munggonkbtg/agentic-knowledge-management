"""A4, A5, B3: file ids, destination paths, and characters that are delimiters in ids but legal in file names."""

from __future__ import annotations

import re

import pytest

from depgraph.core.files import iter_jsonl
from depgraph.upload.store import UploadRejected, normalize_dest_path, normalize_filename
from regression.harness import queue_upload

PAGE = "# Page {n}\n\nSome text about page {n} that is long enough.\n"


# ---------------------------------------------------------------- A4: file ids


@pytest.mark.xfail(strict=True, reason="QA-003")
def test_file_ids_that_differ_only_in_case_do_not_share_a_staged_file(upload_env):  # type: ignore[no-untyped-def]
    """`incoming/<file_id>.md`: on Windows and macOS `Ab.md` and `aB.md` are one file, so the second upload
    overwrites the first one's bytes while job.json keeps the first sha256."""
    svc, _ = upload_env
    job = svc.create()
    svc.add_file(job.job_id, "one.md", PAGE.format(n=1).encode(), file_id="Ab")
    svc.add_file(job.job_id, "two.md", PAGE.format(n=2).encode(), file_id="aB")
    staged = {
        f.file_id: svc.kb.job(job.job_id).incoming_file(f.file_id).read_bytes() for f in svc.job(job.job_id).files
    }
    assert staged["Ab"] == PAGE.format(n=1).encode()


def test_case_twin_file_ids_are_caught_at_commit_not_before(upload_env):  # type: ignore[no-untyped-def]
    """Evidence for QA-003: the plan previews the wrong bytes; the sha256 check in commit_files stops the job."""
    svc, runner = upload_env
    job = svc.create()
    for fid, n, dest in (("Ab", 1, "guide/one.md"), ("aB", 2, "guide/two.md")):
        svc.add_file(job.job_id, f"p{n}.md", PAGE.format(n=n).encode(), file_id=fid)
        svc.update_file(job.job_id, fid, upload_as="new_knowledge", dest_path=dest)
    svc.plan(job.job_id)
    preview = svc.kb.job(job.job_id).preview / "dataset" / "docs" / "guide" / "one.md"
    assert preview.read_text(encoding="utf-8") == PAGE.format(n=2)  # page 2's text under page 1's path
    svc.commit(job.job_id)
    with pytest.raises(Exception):  # noqa: B017 - StageFailed
        svc.run(job.job_id)
    j = svc.job(job.job_id)
    assert j.status == "failed" and "changed after it was checked" in (j.error or "") and not j.retryable


# ---------------------------------------------------------------- A5: whitespace in paths


@pytest.mark.parametrize("bad", ["x.md ", " x.md", "a/ x.md", "a /x.md", "\u00a0a/x.md"])
def test_every_path_part_with_a_space_at_either_end_is_refused_and_named(bad: str):  # type: ignore[no-untyped-def]
    """D7 (decision 106). Before: `x.md ` and ` x.md` were trimmed, `a/ x.md` kept, `a /x.md` refused (A5)."""
    part = next(p for p in bad.split("/") if p != p.strip())
    with pytest.raises(UploadRejected, match=re.escape(f"{part!r} starts or ends with a space")):
        normalize_dest_path(bad)


@pytest.mark.parametrize("bad", ["x.md ", " x.md"])
def test_file_names_follow_the_same_rule(bad: str):  # type: ignore[no-untyped-def]
    with pytest.raises(UploadRejected, match="starts or ends with a space"):
        normalize_filename(bad)


# ---------------------------------------------------------------- B3: delimiter characters in names


@pytest.mark.parametrize("name", ["a#b.md", "x@v0001.md", "a~2.md", "a%20b.md", "-lead.md"])
def test_delimiter_characters_are_accepted_as_document_names(name):  # type: ignore[no-untyped-def]
    assert normalize_dest_path(f"guide/{name}") == f"guide/{name}"


def test_a_page_whose_name_holds_a_hash_is_linked_only_percent_encoded(upload_env):  # type: ignore[no-untyped-def]
    """Refutes B3 for links: `a%23b.md` resolves to `guide/a#b.md`; a bare `a#b.md` is read as path + fragment,
    as in any markdown renderer. `=>` cannot occur (`>` is refused), so pair ids stay unambiguous."""
    svc, runner = upload_env
    job_id = queue_upload(
        svc,
        {
            "guide/a#b.md": (PAGE.format(n="hash"), "new_knowledge"),
            "guide/linker.md": ("# Linker\n\nSee [one](a%23b.md).\n\n## Two\n\nAnd [two](a#b.md).\n", "new_knowledge"),
        },
    )
    svc.run(job_id)
    refs = {
        (e["source"], e["target"])
        for e in iter_jsonl(svc.cfg.layout.edges_structural)
        if e["edge_type"] == "REFERENCES"
    }
    assert ("guide/linker.md#linker", "guide/a#b.md#page-hash") in refs
    assert not any(s == "guide/linker.md#linker/two" for s, _ in refs)


def test_ids_of_a_hash_named_page_break_doc_id_parsing():  # type: ignore[no-untyped-def]
    """`experiments/mentions.py` takes the document of a unit as `unit_id.split("#")[0]`."""
    unit = "guide/a#b.md#_intro"
    assert unit.split("#")[0] == "guide/a"  # not the doc id guide/a#b.md

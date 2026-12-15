"""experiments/impact/audit_events.py on a hand-made corpus and two events."""

from __future__ import annotations

import json
from pathlib import Path

from impact.audit_events import norm, prf, run, section_of

UNITS = [
    {"unit_id": "p/a.md", "doc_id": "p/a.md", "unit_type": "document", "text": "A", "parent_id": None},
    {
        "unit_id": "p/a.md#s",
        "doc_id": "p/a.md",
        "unit_type": "section",
        "text": "Port is  8080 here",
        "parent_id": "p/a.md",
    },
    {
        "unit_id": "p/a.md#s#p1",
        "doc_id": "p/a.md",
        "unit_type": "paragraph",
        "text": "Port is 8080",
        "parent_id": "p/a.md#s",
    },
    {"unit_id": "p/b.md", "doc_id": "p/b.md", "unit_type": "document", "text": "B", "parent_id": None},
    {"unit_id": "p/b.md#t", "doc_id": "p/b.md", "unit_type": "section", "text": "uses 8080 too", "parent_id": "p/b.md"},
    {"unit_id": "p/b.md#u", "doc_id": "p/b.md", "unit_type": "section", "text": "nothing", "parent_id": "p/b.md"},
]


def _dataset(tmp_path: Path) -> tuple[Path, Path]:
    corpus, incoming = tmp_path / "corpus", tmp_path / "incoming_documents"
    corpus.mkdir()
    (corpus / "units.jsonl").write_text("\n".join(json.dumps(u) for u in UNITS) + "\n", encoding="utf-8")
    index = []
    events = {
        "e1": {"must_flag_units": ["p/a.md#s#p1"], "fact": {"old_value": "8080"}, "expected_classification": "x"},
        "e2": {"must_flag_units": [], "expected_classification": "additive"},
    }
    for eid, exp in events.items():
        folder = incoming / "new_knowledge" / eid
        folder.mkdir(parents=True)
        (folder / "document.md").write_text("The port moved from 8080 to 9090.\n", encoding="utf-8")
        exp = {"document_path_in_kb": f"kb/docs/new-{eid}.md", "label_quality": "human-verified", **exp}
        (folder / "expected.json").write_text(json.dumps(exp), encoding="utf-8")
        index.append(
            {
                "event_id": eid,
                "source": "synthetic",
                "split": "dev",
                "upload_as": "new_knowledge",
                "expected_classification": exp["expected_classification"],
                "folder": f"incoming_documents/new_knowledge/{eid}",
            }
        )
    (incoming / "index.jsonl").write_text("\n".join(json.dumps(r) for r in index) + "\n", encoding="utf-8")
    return corpus, incoming


def test_section_of_lifts_blocks_and_rejects_unknown_units() -> None:
    units = {u["unit_id"]: u for u in UNITS}
    assert section_of(units, "p/a.md#s#p1") == "p/a.md#s"
    assert section_of(units, "p/a.md#s") == "p/a.md#s"
    assert section_of(units, "p/a.md") is None
    assert section_of(units, "missing") is None


def test_norm_and_prf() -> None:
    assert norm("Port  IS\n8080") == "port is 8080"
    assert prf({"a", "b"}, {"b", "c", "d"}) == {"found": 2, "gold": 3, "tp": 1, "precision": 0.5, "recall": 0.3333}
    assert prf(set(), set())["precision"] is None


def test_run_reports_labels_and_the_old_value_search(tmp_path: Path) -> None:
    corpus, incoming = _dataset(tmp_path)
    rep = run(corpus, incoming, "dev", "kb/docs/", "p/", scope="p/a")
    s = rep["summary"]
    assert (s["events"], s["scorable_events"], s["events_without_labels"]) == (2, 1, 1)
    e1 = rep["events"][0]
    assert e1["must_flag_sections"] == ["p/a.md#s"] and e1["dest_in_kb"] is False
    # two sections hold "8080", one of them is the label
    assert e1["old_value"]["string_search"] == {"found": 2, "gold": 1, "tp": 1, "precision": 0.5, "recall": 1.0}
    assert e1["old_value"]["in_document_md"] is True
    assert s["old_value"]["label_sections_holding_it_share"] == 1.0
    assert "old_value" not in rep["events"][1]


def test_label_files_and_their_hash_follow_the_split(tmp_path: Path) -> None:
    """QA-023 (decision 113): summary.json's labels_sha256 covers index.jsonl and the split's expected.json files."""
    from depgraph.shared.common import files_sha256
    from impact.audit_events import label_files

    _, incoming = _dataset(tmp_path)
    files = label_files(incoming, "dev")
    assert [f.relative_to(incoming).as_posix() for f in files] == [
        "index.jsonl",
        "new_knowledge/e1/expected.json",
        "new_knowledge/e2/expected.json",
    ]
    assert label_files(incoming, "test") == [incoming / "index.jsonl"]
    before = files_sha256(files, incoming)
    (incoming / "new_knowledge" / "e1" / "document.md").write_text("other text\n", encoding="utf-8")
    assert files_sha256(files, incoming) == before  # the document is not a label
    (incoming / "new_knowledge" / "e2" / "expected.json").write_text('{"must_flag_units": ["x"]}', encoding="utf-8")
    assert files_sha256(files, incoming) != before

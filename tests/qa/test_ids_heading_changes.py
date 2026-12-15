"""B1 / B2: section ids are `doc_id#` + slugs of the heading path, duplicates numbered `~2` by position. What an
edit does to ids, to the plan's section diff, and to the DEPENDS bookkeeping."""

from __future__ import annotations

from typing import Any

from depgraph.shared.files import iter_jsonl
from depgraph.shared.ingest.markdown import slug
from qa.harness import queue_upload

DOC = "guide/topic.md"
T = f"{DOC}#topic/"  # level-1 heading "Topic" is the top of every heading path
TH = f"{DOC}#" + slug("หัวข้อ") + "/"


def _plan_sections(svc, text: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    job = svc.create()
    f = svc.add_file(job.job_id, "topic.md", text.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=DOC)
    planned = svc.plan(job.job_id)
    svc.cancel(job.job_id)
    return planned.plan["files"][0]["sections"]  # type: ignore[index]


def _base(svc, text: str) -> list[str]:  # type: ignore[no-untyped-def]
    svc.run(queue_upload(svc, {DOC: (text, "new_knowledge")}))
    return [n["node_id"] for n in iter_jsonl(svc.cfg.layout.nodes) if n["node_id"].startswith(DOC + "#")]


THAI_HEAD = "# หัวข้อ\n\nบทนำของหน้า\n\n"
THAI_V1 = THAI_HEAD + "## มี\n\nส่วนที่หนึ่ง มีข้อความยาวพอสมควร\n\n## มิ\n\nส่วนที่สอง มิใช่ส่วนแรก\n"
THAI_V2 = THAI_HEAD + "## ม\n\nส่วนใหม่ที่เพิ่มด้านบน\n\n" + THAI_V1[len(THAI_HEAD) :]
ENG_V1 = "# Topic\n\nIntro.\n\n## Me\n\nPart one has enough text.\n\n## Mi\n\nPart two is not part one.\n"
ENG_V2 = ENG_V1.replace("## Me", "## M\n\nA new part added on top.\n\n## Me")


def test_combining_marks_stay_in_slugs():  # type: ignore[no-untyped-def]
    """Decision 105 (QA-012). Before, NFKD and `\\w` dropped every mark: all three of each group were equal."""
    assert len({slug("มี"), slug("มิ"), slug("ม")}) == 3
    assert slug("ガス") != slug("カス")  # Japanese voicing mark
    assert len({slug("कि"), slug("का"), slug("क")}) == 3  # Devanagari vowel signs
    assert slug("Getting Started_with K8s") == "getting-started-with-k8s"  # ASCII: as before
    # unchanged on purpose (punctuation and symbols, not marks): QA-017 is not in this round
    assert slug("C++") == slug("C#") == "c" and slug("🚀") == slug("!!!") == "x"


def test_adding_a_thai_section_on_top_keeps_the_ids_of_unchanged_sections(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    ids = _base(svc, THAI_V1)
    assert TH + "มี" in ids and TH + "มิ" in ids  # decision 105: told apart by their text (was ม and ม~2)
    diff = _plan_sections(svc, THAI_V2)
    assert diff["changed"] == []


def test_adding_a_thai_section_on_top_now_matches_the_english_control(upload_env):  # type: ignore[no-untyped-def]
    """QA-012: before decision 105 this edit reported 2 unchanged sections as changed (positional ids)."""
    svc, _ = upload_env
    _base(svc, THAI_V1)
    assert _plan_sections(svc, THAI_V2) == {"added": [TH + "ม"], "changed": [], "removed": []}


def test_english_control_adds_one_section(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    _base(svc, ENG_V1)
    eng = _plan_sections(svc, ENG_V2)
    assert eng == {"added": [T + "m"], "changed": [], "removed": []}


def test_a_duplicate_english_heading_inserted_earlier_shifts_ids_too(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    v1 = "# Topic\n\nIntro.\n\n## Example\n\nFirst example text.\n\n## Notes\n\nNotes text.\n"
    v2 = (
        "# Topic\n\nIntro.\n\n## Example\n\nA new first example.\n\n"
        "## Example\n\nFirst example text.\n\n## Notes\n\nNotes text.\n"
    )
    _base(svc, v1)
    d = _plan_sections(svc, v2)
    assert d["changed"] == [T + "example"] and d["added"] == [T + "example~2"]  # an edit that is an insert


def test_renaming_one_heading_is_remove_plus_add(upload_env):  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    _base(svc, ENG_V1)
    d = _plan_sections(svc, ENG_V1.replace("## Mi", "## Second part"))
    assert d == {"added": [T + "second-part"], "changed": [], "removed": [T + "mi"]}


def test_a_title_only_change_marks_the_pages_sections_for_the_depends_round(upload_env):  # type: ignore[no-untyped-def]
    """Refutes B1's stale-judgement worry: a front-matter title change (no section text changes) still puts the
    page's sections in pending_sections, so the DEPENDS round is asked for."""
    svc, _ = upload_env
    fm = "---\ntitle: {t}\n---\n\nIntro text of the page.\n\n## Me\n\nPart one has enough text.\n"
    _base(svc, fm.format(t="Old title"))
    svc.run(queue_upload(svc, {DOC: (fm.format(t="Completely different title"), "existing_knowledge_update")}))
    assert sorted(s for s in svc.state().pending_sections if s.startswith(DOC)) == [f"{DOC}#_intro", f"{DOC}#me"]

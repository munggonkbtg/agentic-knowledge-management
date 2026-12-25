"""One test per defect of the 2026-12-25 audit: each fails on the code as it was before the fix."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from depgraph.clients import embedding
from depgraph.clients.llm import SCHEMA, bad_rows, parse_json_object
from depgraph.core.config import Config
from depgraph.core.runrecord import REPO, git_commit
from depgraph.graph.passages import section_body
from depgraph.ingest.markdown import clean
from depgraph.pipeline import g1_structural, g2_related
from depgraph.pipeline.common import keep_inputs_record
from depgraph.pipeline.g5_neo4j import built_from_other_nodes
from depgraph.upload.review import lost_share
from regression.harness import NEW_SETUP, SETUP, queue_upload
from regression.test_purge import LEAKED, SPACED, _leak_then_fix, holders

PARAGRAPHS = [
    f"Step {i}: restart the {w} service and check that the {w} port answers." for i, w in enumerate("abcdefgh")
]


def test_text_that_is_replaced_counts_as_lost_even_when_the_new_text_reuses_its_words() -> None:
    old = "\n\n".join(PARAGRAPHS)
    # every word of the four removed paragraphs is somewhere in the new ones, so word by word nothing was lost
    other = ["Step 4 5 6 7: e f g h.", "Restart the service and the service.", "Check that the port answers that."]
    assert lost_share(old, "\n\n".join(PARAGRAPHS[:4] + other * 4)) >= 0.3
    assert lost_share(old, "\n\n".join(reversed(PARAGRAPHS))) == 0  # moved paragraphs are not lost
    assert lost_share(old, "\n\n".join(PARAGRAPHS[:4])) == 0.5


def test_comments_shown_in_code_stay_and_a_comment_never_spans_two_code_spans() -> None:
    assert "<!-- set the port -->" in clean("```html\n<!-- set the port -->\n<port>80</port>\n```\n", is_code=True)
    page = "Open with `<!--` here.\n\nNever delete backups.\n\nClose with `-->` there.\n\n<!-- gone -->\n"
    assert "Never delete backups." in clean(page) and "gone" not in clean(page)


def test_a_link_definition_under_a_heading_and_a_two_line_setext_heading_pass_g1(upload_env) -> None:  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    page = NEW_SETUP + "\n## Links\n\n[inst]: https://example.com/install\n\nRun the [installer][inst] now.\n"
    assert svc.run(queue_upload(svc, {SETUP: (page, "existing_knowledge_update")})).status == "succeeded"
    assert section_body("Long title\ncontinued here\n===\nBody\n\n---\nmore", 1) == "Body\n\n---\nmore"


def test_a_stopped_stage_keeps_the_record_that_makes_g5_refuse_old_edges(make_config: Callable[..., Config]) -> None:
    cfg = make_config()
    lay = cfg.layout
    lay.nodes.parent.mkdir(parents=True, exist_ok=True)
    lay.nodes.write_text("new text\n", encoding="utf-8")
    stats = lay.stats("g3_depends_within")
    stats.parent.mkdir(parents=True, exist_ok=True)
    stats.write_text(json.dumps({"inputs_sha256": {lay.rel(lay.nodes): "0" * 64}}), encoding="utf-8")
    assert built_from_other_nodes(lay, "g3_depends_within")
    stopped: dict = {"stopped": "parse_error_rate"}
    keep_inputs_record(cfg, "g3_depends_within", stopped)
    stats.write_text(json.dumps(stopped), encoding="utf-8")
    assert built_from_other_nodes(lay, "g3_depends_within")  # before: the stopped run's stats had no record


def test_purge_also_removes_the_same_bytes_staged_by_a_draft_job(upload_env, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    draft = svc.create()
    svc.add_file(draft.job_id, "setup.md", LEAKED.encode())
    _leak_then_fix(svc)
    assert svc.purge(SETUP, 2, "a citizen ID was uploaded", execute=True).status == "succeeded"
    assert holders(tmp_path, SPACED.encode()) == []


def test_a_page_that_leaves_the_scope_asks_for_a_confirmation(upload_env) -> None:  # type: ignore[no-untyped-def]
    svc, _ = upload_env
    spec = "scope:\n  exclude_front_matter_true: [draft]\n"
    (svc.kb.dataset_root / "dataset.yaml").write_text(spec, encoding="utf-8")
    text = "---\ndraft: true\n---\n" + (svc.kb.docs / SETUP).read_text(encoding="utf-8")
    job = svc.create()
    f = svc.add_file(job.job_id, "setup.md", text.encode())
    svc.update_file(job.job_id, f.file_id, upload_as="existing_knowledge_update", dest_path=SETUP)
    reviews = svc.plan(job.job_id).plan["reviews"]
    assert "R20" in [r["rule"] for r in reviews]
    assert not any("now reaches" in r["text"] for r in reviews)  # links to it reach nothing: the page is gone


def test_a_page_with_a_byte_that_is_not_utf8_can_be_updated(upload_env) -> None:  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    path = svc.kb.docs / SETUP
    path.write_bytes(path.read_bytes() + b"caf\xe9\n")
    assert runner("g0", ["--no-env"], svc.kb.kb / "g0.log", None).exit_code == 0
    svc.kb.versions.unlink()
    svc.init()
    assert svc.run(queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})).status == "succeeded"


def test_an_answer_that_quotes_a_think_tag_is_still_read() -> None:
    quoting = {"depends": "no", "reason": "the <think> tag"}
    assert parse_json_object(json.dumps(quoting)) == quoting
    assert parse_json_object('<think>draft {"depends":"no"}') is None  # unclosed thinking is still no answer


def test_cache_clean_lists_answers_a_stage_read_as_the_wrong_shape(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "llm.sqlite")
    db.execute(SCHEMA)
    row = ("k1", "p1", "m", "{}", '{"depends": true}', None, '{"depends": true}', 1, 1, 0.1, "stop", "t")
    db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row)
    db.commit()
    db.close()
    assert bad_rows(tmp_path / "llm.sqlite") == []
    assert bad_rows(tmp_path / "llm.sqlite", wrong_shape=["k1", "absent"]) == [("k1", "p1", "m", "wrong_shape")]


def test_vectors_are_saved_chunk_by_chunk(make_config: Callable[..., Config], tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config()
    calls: list[int] = []

    def encode(cfg: Config, texts: list[str]) -> tuple[np.ndarray, dict]:
        calls.append(len(texts))
        if len(calls) == 2:
            raise RuntimeError("out of memory")
        return np.ones((len(texts), 4), dtype=np.float32), {"encode_seconds": 0.5}

    monkeypatch.setattr(embedding, "_encode", encode)
    monkeypatch.setattr(embedding, "SAVE_EVERY", 2)
    texts = ["a", "b", "c", "d", "e"]
    with pytest.raises(RuntimeError):
        embedding.embed_texts(cfg, texts, tmp_path)
    _, info = embedding.embed_texts(cfg, texts, tmp_path)
    assert info["cached"] == 2 and info["embedded"] == 3 and calls == [2, 2, 2, 1]  # the first chunk was kept


def test_the_tokenizer_and_the_provider_are_part_of_the_resume_fingerprints(make_config: Callable[..., Config]) -> None:
    cfg = make_config()
    other = cfg.model_copy(update={"embedding": cfg.embedding.model_copy(update={"tokenizer": "org/other"})})
    assert g1_structural._fingerprint(cfg, {}) != g1_structural._fingerprint(other, {})
    api = cfg.model_copy(update={"embedding": cfg.embedding.model_copy(update={"provider": "openai"})})
    assert g2_related._fingerprint(cfg, []) != g2_related._fingerprint(api, [])


@pytest.mark.real_git
def test_a_data_folder_inside_this_repository_has_no_commit_of_its_own() -> None:
    assert git_commit(REPO / "src") is None and git_commit(REPO) is not None


# ---------------------------------------------------------------- experiments/impact


def test_pilot_precision_at_k_does_not_depend_on_how_many_sections_a_run_returns() -> None:
    from impact.pilot_score import score_event

    units = {f"d{i}.md#s": {"unit_id": f"d{i}.md#s", "unit_type": "section", "doc_id": f"d{i}.md"} for i in range(30)}
    expected = {"document_path_in_kb": "kubernetes/docs/x.md", "must_flag_units": ["d0.md#s"]}
    event = {"event_id": "e", "expected": expected}
    short, long = ({"affected": [{"unit_id": f"d{i}.md#s"} for i in range(n)]} for n in (2, 20))
    a, b = score_event(event, short, units), score_event(event, long, units)
    assert a["precision"] != b["precision"] and a["precision@5"] == b["precision@5"] == 0.2


def test_cases_of_one_fact_on_one_page_are_resampled_together_and_human_reviewed_rows_are_shown() -> None:
    from impact.harness import HUMAN_CHECKED, bootstrap_interval

    vals, twins = [0.0] * 6 + [1.0] * 6, ["f1"] * 6 + ["f2"] * 6
    assert bootstrap_interval(vals, 13, clusters=twins) == (0.0, 1.0)  # two observations: any mean is possible
    assert bootstrap_interval(vals, 13) == bootstrap_interval(vals, 13, clusters=list("abcdefghijkl")) != (0.0, 1.0)
    assert "human-reviewed" in HUMAN_CHECKED  # what within_doc.apply_reviews writes


def test_baseline_arguments_come_from_the_parser_and_results_are_not_overwritten(tmp_path: Path) -> None:
    import run_impact

    args = run_impact.build_parser().parse_args(["--config", "c.yaml", "--methods", "bm25"])
    kb = SimpleNamespace(text={"a#s": "x y"}, doc_of={"a#s": "a"}, units={})
    assert list(run_impact.build_methods(args, kb, ["x"])[0]) == ["bm25"]  # a bare Namespace lacked 3 attributes
    (tmp_path / "summary.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="already holds results"):
        run_impact.run(["--corpus", str(tmp_path), "--out", str(tmp_path)])


def test_within_document_git_cases_follow_the_human_review(tmp_path: Path) -> None:
    from impact.within_doc import LABELS, apply_reviews

    case = {"case_id": "c1", "source": "git", "gold_sections": ["a#1", "a#2", "a#3"], "drop_sections": [],
            "label_quality": "git co-change"}  # fmt: skip
    other = next(x for x in LABELS if x not in ("must_update", "unsure"))
    rows = [("review_claude.jsonl", "a#1", other), ("review_claude.jsonl", "a#2", "must_update"),
            ("review_claude.jsonl", "a#3", "must_update"), ("review_human.jsonl", "a#1", "must_update"),
            ("review_human.jsonl", "a#2", other), ("review_human.jsonl", "a#3", "unsure")]  # fmt: skip
    for name, section, label in rows:
        with (tmp_path / name).open("a", encoding="utf-8") as f:
            f.write(json.dumps({"case_id": "c1", "section": section, "label": label}) + "\n")
    apply_reviews([case], tmp_path)
    assert case["label_quality"] == "human-reviewed"  # the person's labels win over the AI review's
    assert case["gold_sections"] == ["a#1"] and case["drop_sections"] == ["a#3"]

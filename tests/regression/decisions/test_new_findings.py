"""Defects found while running the plan; no case in test_cases.md describes them."""

from __future__ import annotations

import itertools

import pytest

from depgraph.upload.service import StageFailed
from regression.decisions.common import CORPORA, NEW_01_PAGES, PODS, add_sentence, asks, says


def test_new_01_pages_that_pass_the_plan_and_stop_g1(case, make_env):
    """Fixed by decision 119. G1's passage check stopped on these valid pages; the plan (ingest only) did not see it,
    so the job failed after docs/ was written and the knowledge base was stale until someone rolled back."""
    page = "---\ntitle: Leave\n---\n\nText.\n\n## Days\n\nTen days.\n"
    files = {p.rsplit("/", 1)[-1]: (CORPORA["K"] / "docs" / p).read_text(encoding="utf-8") for p in NEW_01_PAGES}
    files["space-after-front-matter.md"] = page.replace("---\n\nText", "--- \n\nText")
    note = "{{< comment >}}\nTODO: x\n\n- item\n\n{{< /comment >}}"
    files["small-comment-with-a-list.md"] = page + f"\n{note}\n\nMore.\n"
    files["small-shortcode-over-two-lines.md"] = page + '\nA [x](/docs/{{< param "version"\n>}}/#a) object.\n'
    for name, text in files.items():
        env = make_env()
        job = env.draft({PODS + name: text})
        plan = env.svc.plan(job).plan
        for f in env.svc.job(job).files:
            if f.blocked_kinds():
                env.svc.override_file(job, f.file_id, "public Kubernetes example")
                plan = env.svc.plan(job).plan
        env.svc.commit(job, "qa")
        try:
            env.svc.run(job)
            failed = None
        except StageFailed as e:
            failed = e.job.error
        case.must(f"{name}: can be uploaded, or the plan says it cannot", not failed or says(plan, "passage", "g1"),
                 f"{failed}; kb_state {env.svc.state().kb_state}")  # fmt: skip
        if failed:
            env.svc.rollback(job)
            case.must(f"{name}: rollback recovers", not env.broken_invariants(), env.broken_invariants())
    case.done()


def test_new_02_wrong_document_warning(case, make_env):
    """Decision 95 warns when an update keeps none of the old sections. Nearly every page has an `_intro` section, so
    one always stays and the warning never comes."""
    env = make_env()
    pages = sorted(p.relative_to(env.docs).as_posix() for p in env.docs.rglob("*.md"))
    silent, n = [], 0
    for a, b in itertools.permutations(pages, 2):
        n += 1
        if not asks(env.plan({a: env.read(b)}), "R3", "R4"):
            silent.append((a.rsplit("/", 1)[-1], b.rsplit("/", 1)[-1]))
    case.bug("every page replaced by another page is warned", not silent, f"silent for {len(silent)} of {n} swaps")
    case.done()


@pytest.mark.slow
def test_new_03_share_of_pages_with_an_intro(case, make_env):
    env = make_env("K")
    docs = {n["doc_id"] for n in env.nodes().values()}
    intro = {n["doc_id"] for k, n in env.nodes().items() if k.endswith("#_intro")}
    case.note("pages with an _intro section", f"{len(intro)}/{len(docs)}")
    assert add_sentence
    case.done()

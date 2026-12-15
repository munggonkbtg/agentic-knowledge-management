"""F1: every gold id of the 445 impact events resolves in the corpus built from kms-dataset (labels read only to
check ids; no method is run on any split)."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT.parent / "kms-dataset" / "kubernetes"
pytestmark = [pytest.mark.slow, pytest.mark.skipif(not (DATASET / "docs").is_dir(), reason="kms-dataset not beside")]


@pytest.fixture(scope="module")
def counts() -> dict[str, Counter]:
    sys.path.insert(0, str(ROOT / "experiments"))
    from depgraph.shared.files import read_jsonl
    from depgraph.shared.ingest import build_corpus
    from depgraph.shared.ingest.dataset import open_source
    from impact.audit_events import load_events, section_of

    _, units, _, _ = build_corpus(open_source(DATASET))
    u = {x["unit_id"]: x for x in units}
    inc = DATASET / "eval" / "incoming_documents"
    out: dict[str, Counter] = {}
    for split in sorted({r["split"] for r in read_jsonl(inc / "index.jsonl")}):
        c: Counter = Counter()
        for e in load_events(inc, split, "kubernetes/docs/", "content/en/docs/"):
            lifted = [section_of(u, x) for x in e.must_flag_units]
            c["events"] += 1
            c["units"] += len(e.must_flag_units)
            c["unresolved"] += sum(s is None for s in lifted) + sum(x not in u for x in e.not_to_change)
            c["dest_missing"] += e.upload_as != "new_knowledge" and e.dest_doc_id not in u
            c["no_gold"] += not any(lifted)
        out[split] = c
    return out


def test_every_gold_id_resolves(counts: dict[str, Counter]) -> None:
    assert {s: (c["events"], c["units"], c["unresolved"], c["dest_missing"]) for s, c in counts.items()} == {
        "dev": (130, 288, 0, 0),
        "test": (315, 621, 0, 0),
    }


def test_events_without_gold_are_not_scored(counts: dict[str, Counter]) -> None:
    """F5 validity threat: 37 dev / 85 test events have nothing to flag and harness.evaluate skips them, so a
    method that flags many pages on a no-impact upload is never penalised."""
    assert (counts["dev"]["no_gold"], counts["test"]["no_gold"]) == (37, 85)


def test_masked_links_with_an_unmasked_sibling_to_the_same_page() -> None:
    """F3 / QA-022 (dataset): two RQ1 masks (1 dev, 1 test) hide a link while the same block keeps a second link
    to a section of the same page (`page/#fragment`); G1 removes only the exact href, so the target page stays in
    the text and in an unmasked REFERENCES edge. validate_graph's leak check uses the same exact-href rule, so it
    cannot see it."""
    import json

    from depgraph.g1_structural import mask_href, remove_link
    from depgraph.shared.ingest import build_corpus
    from depgraph.shared.ingest.dataset import open_source

    _, units, _, _ = build_corpus(open_source(DATASET))
    u = {x["unit_id"]: x for x in units}
    rows = [json.loads(line) for line in (DATASET / "eval" / "rq1" / "link_masks.jsonl").open(encoding="utf-8")]
    left = [m["split"] for m in rows if mask_href(m) in remove_link(u[m["source_unit_id"]]["text"], mask_href(m))[0]]
    assert (len(rows), sorted(left)) == (388, ["dev", "test"])

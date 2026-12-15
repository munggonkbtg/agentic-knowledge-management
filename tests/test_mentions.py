"""experiments/mentions.py: alias matching, filters and mask recall on a tiny run folder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import mentions as mn

P = "docs/"


def jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def sec(doc: str, slug: str, text: str, order: int = 0) -> dict[str, Any]:
    return {
        "node_id": f"{doc}#{slug}",
        "node_type": "Section",
        "doc_id": doc,
        "order": order,
        "heading_path": [slug],
        "text": text,
    }


def test_tokens_matching_and_targets() -> None:
    assert mn.norm("Init Containers") == mn.norm("init container") == "init container"
    assert mn.norm("class") == "class"  # -ss is not a plural
    toks = mn.tokens("the pod lifecycle of a pod")
    assert mn.find_aliases(toks, {"pod": 1, "pod lifecycle": 1}, 2) == ["pod lifecycle", "pod"]  # longest, no overlap
    assert "Secret" not in mn.plain_text("Use `Secret` or [Secret](/x/) here.\n```\nSecret\n```\n## Secret")
    cands = {"a/x/conf.md": "title", "b/conf.md": "title"}
    assert mn.pick_target(cands, "a/x/y/page.md") == "a/x/conf.md"  # the one whose folder holds the source
    assert mn.pick_target(cands, "c/page.md") is None  # ambiguous


def test_build_filters_and_mask_recall(tmp_path: Path) -> None:
    pod, init, cfg1, cfg2 = P + "pods/pod.md", P + "pods/init-containers.md", P + "a/c.md", P + "b/c.md"
    src, net = P + "pods/use.md", P + "pods/networking.md"
    jsonl(
        tmp_path / "corpus" / "documents.jsonl",
        [
            {"doc_id": pod, "title": "Pod Lifecycle", "front_matter": {}},
            {"doc_id": init, "title": "Init Containers", "front_matter": {}},
            {"doc_id": cfg1, "title": "Configuration", "front_matter": {}},
            {"doc_id": cfg2, "title": "Configuration", "front_matter": {}},
            {"doc_id": src, "title": "Using things", "front_matter": {}},
            {"doc_id": net, "title": "Cluster Networking", "front_matter": {}},  # file name gives "networking"
        ],
    )
    jsonl(
        tmp_path / "nodes.jsonl",
        [
            sec(pod, "_intro", "About pods."),
            sec(init, "_intro", "About init."),
            sec(cfg1, "_intro", "x"),
            sec(cfg2, "_intro", "y"),
            sec(src, "_intro", "Read about init containers. See the Pod Lifecycle. Configuration matters."),
            sec(src, "more", "Pod lifecycle again, with a [link](/pods/pod/).", order=1),
            sec(net, "_intro", "z"),
            sec(src, "net", "Networking first, then cluster networking.", order=2),
        ],
    )
    jsonl(
        tmp_path / "edges_structural.jsonl",
        [  # the `more` section already links to the pod page
            {"edge_type": "REFERENCES", "source": f"{src}#more", "target": f"{pod}#_intro"},
        ],
    )
    jsonl(
        tmp_path / "corpus" / "edges.jsonl",
        [
            {
                "edge_id": "e1",
                "source": f"{src}#more#p1",
                "edge_type": "REFERENCES",
                "target": pod,
                "evidence": {"anchor_text": "pod lifecycle", "n_occurrences": 1},
            },
            {
                "edge_id": "masked",
                "source": f"{src}#more#p1",
                "edge_type": "REFERENCES",
                "target": init,
                "evidence": {"anchor_text": "init containers", "n_occurrences": 5},
            },
            {  # the masked URL again, in a sibling block of the mask's section: G1 removes it from the text too
                "edge_id": "sibling",
                "edge_type": "REFERENCES",
                "source": f"{src}#_intro#p2",
                "target": init,
                "evidence": {"anchor_text": "init containers", "raw_link": "/pods/init/", "n_occurrences": 2},
            },
            {
                "edge_id": "e2",
                "source": f"{src}#more#p1",
                "edge_type": "REFERENCES",
                "target": net,
                "evidence": {"anchor_text": "cluster networking", "n_occurrences": 1},
            },
        ],
    )
    sid = f"{src}#_intro"
    jsonl(
        tmp_path / "corpus" / "units.jsonl",
        [
            {"unit_id": src, "unit_type": "document", "parent_id": None},
            {"unit_id": sid, "unit_type": "section", "parent_id": src},
            {"unit_id": f"{sid}#p1", "unit_type": "paragraph", "parent_id": sid},
            {"unit_id": f"{sid}#p2", "unit_type": "paragraph", "parent_id": sid},
        ],
    )
    mask = {
        "edge_id": "masked",
        "source_unit_id": f"{sid}#p1",
        "target": init,
        "anchor_text": "init containers",
        "raw_link": "/pods/init/",
    }
    edges, c, aliases, sections = mn.build(tmp_path, [mask])

    by = {(e["source"], e["target_doc"]): e for e in edges}
    # Configuration is ambiguous
    assert set(by) == {(f"{src}#_intro", pod), (f"{src}#_intro", init), (f"{src}#net", net)}
    assert c["dropped_ambiguous"] == 1 and c["skipped_has_link"] == 1
    assert by[(f"{src}#_intro", init)]["link_prob"] == 0  # neither the masked link nor its sibling counts
    # both names of the networking page are in the section: the edge keeps the stronger one, not the first one
    assert (by[(f"{src}#net", net)]["alias"], by[(f"{src}#net", net)]["count"]) == ("cluster networking", 2)
    assert by[(f"{src}#_intro", pod)]["link_prob"] == round(1 / (2 + 1), 4)  # 1 anchor / (2 plain + 1 anchor)

    found = mn.mask_recall(edges, [mask], sections, 0.0, aliases)
    assert found["all_masks"] == {"n": 1, "found": 1, "recall": 1.0, "ci95": mn.wilson(1, 1)}
    assert mn.mask_recall(edges, [mask], sections, 0.1, aliases)["all_masks"]["found"] == 0


def test_snippet_shows_the_mention_outside_code() -> None:
    text = "Set `adminSecretName` first.\n\n" + "x " * 200 + "Then store it in a Secret object."
    s = mn.snippet(text, "secret", width=60)
    assert "Secret object" in s and "adminSecretName" not in s and s.startswith("…")


def test_precision() -> None:
    rows = [{"label": "yes"}, {"label": "No "}, {"label": "unsure"}, {"label": ""}]
    assert mn.precision(rows) == {
        "labelled": 2,
        "yes": 1,
        "no": 1,
        "unsure_or_blank": 2,
        "precision": 0.5,
        "ci95": mn.wilson(1, 2),
    }

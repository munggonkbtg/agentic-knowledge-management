"""depgraph_upload/match.py: which current document an uploaded file probably updates (decision 95)."""

from __future__ import annotations

from typing import Any

from depgraph_upload.match import Library, describe, find_matches, name_key, norm, profile

P = "docs/"
PDB = ["Voluntary and involuntary disruptions", "Dealing with disruptions", "Pod disruption budgets",
       "PodDisruptionBudget example", "Separating cluster owner roles"]  # fmt: skip


def doc(path: str, title: str, headings: list[str], level1: str | None = None) -> list[dict[str, Any]]:
    """The units of one document as the corpus holds them (document + sections with heading levels)."""
    units: list[dict[str, Any]] = [{"doc_id": P + path, "unit_type": "document", "heading_path": [title]}]
    if level1:
        units.append({"doc_id": P + path, "unit_type": "section", "heading_level": 1, "heading_path": [title, level1]})
    for h in headings:
        units.append({"doc_id": P + path, "unit_type": "section", "heading_level": 2, "heading_path": [title, h]})
    return units


def library() -> Library:
    common = ["What's next", "Before you begin"]  # in every document: never counted
    units = [
        *doc("pods/disruptions.md", "Disruptions", [*PDB, *common]),
        *doc("net/calico-network-policy.md", "Calico", ["Install Calico", *common]),
        *doc("agents/agent-101-20260102.md", "agent 101", ["Setup", *common]),
        *doc("a/overview.md", "Overview A", common),
        *doc("b/overview.md", "Overview B", common),
        *doc("pods/_index.md", "Pods", common),
        *doc("plain/deploy.md", "deploy.md", ["Rollback", *common], level1="Deploy"),  # no front matter
    ]
    return Library.from_units(units, P)


def page(title: str | None, headings: list[str]) -> str:
    fm = f"---\ntitle: {title}\n---\n" if title else ""
    return fm + "".join(f"## {h}\n\ntext\n\n" for h in headings)


def one(name: str, text: str, skip: str | None = None) -> tuple[str, str, list[str]] | None:
    ms = find_matches(name, text, library(), skip)
    return (ms[0].path, ms[0].level, list(ms[0].reasons)) if ms else None


def test_names_and_text_are_normalised() -> None:
    assert name_key("disruptions-v2.md") == name_key("Disruptions_V3.md") == "disruptions"
    assert name_key("agent-101-20270103.md") == name_key("agent-101-2026-01-02.md") == "agent-101"
    assert name_key("guide-final (1).md") == "guide"
    assert name_key("_index.md") == name_key("README.md") == ""  # one per folder: says nothing
    assert norm("Pod Disruption  Budgets!") == "pod disruption budgets"
    assert norm("การ ติดตั้ง") == "การ ติดตั้ง"  # Thai vowel marks keep the words whole
    text = "---\ntitle: Agent 101\n---\n# Agent 101 {#top}\n\n```\n# not a heading\n```\n## Setup\n"
    assert profile(text) == ({"agent 101"}, {"agent 101", "setup"})


def test_the_three_cases_from_the_design() -> None:
    body = page("Disruptions", PDB)
    assert one("distruptions.md", body) == (
        "pods/disruptions.md",
        "likely",
        ["similar_name", "same_title", "same_headings"],
    )
    assert one("disruptions-v2.md", page(None, PDB[:2])) == ("pods/disruptions.md", "likely", ["same_name"])
    assert one("agent-101-20270103.md", page("agent 101", ["Setup"])) == (
        "agents/agent-101-20260102.md",
        "likely",
        ["same_name", "same_title"],
    )


def test_renamed_file_with_the_same_headings_and_a_plain_markdown_title() -> None:
    assert one("pdb-guide.md", page(None, PDB)) == ("pods/disruptions.md", "likely", ["same_headings"])
    assert one("deployment-notes.md", "# Deploy\n\ntext\n") == ("plain/deploy.md", "likely", ["same_title"])


def test_what_must_not_match_or_only_as_possible() -> None:
    assert one("disruption-budget.md", page("PDB budget", ["Limits"])) is None  # ratio 0.71: a new document
    assert one("cilium-network-policy.md", page("Cilium", ["Install Cilium"])) == (
        "net/calico-network-policy.md",
        "possible",  # 0.857 alike and nothing else
        ["similar_name"],
    )
    assert one("_index.md", page("Nodes", ["Heartbeats"])) is None  # index files never match by name
    assert one("overview.md", page("Intro", []))[1] == "possible"  # type: ignore[index]  # a name 2 documents have
    assert one("x.md", page("Other", ["What's next", "Before you begin"])) is None  # common headings never count


def test_skip_ranking_limit_and_description() -> None:
    assert one("disruptions.md", page("Disruptions", PDB), skip="pods/disruptions.md") is None  # its own path
    ms = find_matches("overview.md", page("Overview A", []), library())
    assert [m.path for m in ms] == ["a/overview.md", "b/overview.md"]  # same name and title ranks first
    assert describe(find_matches("distruptions.md", page("Disruptions", PDB), library())[0]) == (
        "pods/disruptions.md (similar file name 0.957, same title, 5/5 headings)"
    )

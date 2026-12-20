"""CC-01..14 (what changed in a page) and VR-01..11 (versions)."""

from __future__ import annotations

import re

import pytest

from depgraph.upload.store import docs_sha256
from regression.decisions.common import (
    PODS,
    UPDATE,
    add_sentence,
    dev_events,
    edit_once,
    event,
    h2_blocks,
    paragraphs,
    raw_links,
    read_jsonl,
    refused,
    says,
    set_fm,
    sha,
    split_fm,
)

DIS, INIT, LIFE, EPH, IDX = (PODS + n for n in ("disruptions.md", "init-containers.md", "pod-lifecycle.md",
                                                "ephemeral-containers.md", "_index.md"))  # fmt: skip
NAMES, VOLUMES = "concepts/overview/working-with-objects/names.md", "concepts/storage/volumes.md"
MEM = "tasks/administer-cluster/manage-resources/memory-default-namespace.md"


def BODY_SPACE(data: bytes) -> bytes:  # noqa: N802
    """A space after every line of the body; the front matter's --- lines stay (a space there is NEW-01)."""
    fm, body = split_fm(data.decode())
    return (fm + re.sub(r"(?m)(\S)$", r"\1 ", body)).encode()


def diff_of(plan, rel):
    f = next(f for f in plan["files"] if f["dest_path"] == rel)["sections"]
    return tuple({x.split("#", 1)[1] for x in f[k]} for k in ("added", "changed", "removed"))


def test_cc_01_nothing_changed(case, make_env):
    env = make_env()
    before = env.svc.kb.versions.read_bytes()
    job = env.draft({LIFE: env.read(LIFE)})
    plan = env.svc.plan(job).plan
    case.must("unchanged, with a warning", plan["files"][0]["unchanged"] and says(plan, "skipped"), plan["warnings"])
    case.must("commit refused", refused(lambda: env.svc.commit(job)))
    case.must("no version written", env.svc.kb.versions.read_bytes() == before)
    n = len(env.records())
    env.up({LIFE: env.read(LIFE), DIS: add_sentence(env.read(DIS), "X.")})
    case.must("mixed job: one new version only", len(env.records()) == n + 1 and len(env.current(LIFE)) == 1)
    case.done()


def anchor_case(case, env, text, anchor):
    raw = raw_links(env.docs, NAMES, anchor)
    sec = next(k for k in env.nodes() if k.endswith(f"names.md#names/{anchor}") or k.endswith(f"names.md#{anchor}"))
    into = {e for e in env.refs() if e[1] == sec}
    plan = env.plan({NAMES: text})
    said = len(plan["newly_broken_links"])
    case.note(
        "links to the anchor: raw count, pages, graph edges", f"{len(raw)}, {len({p for p, _ in raw})}, {len(into)}"
    )
    case.bug("every link that loses its section is reported (H5)", said >= len(raw) and raw, f"{said} of {len(raw)}")
    env.up({NAMES: text})
    now = env.refs()
    moved = {s for s, _ in into if any(a == s and env.rel(b).startswith(NAMES) for a, b in now)}
    case.note("sources whose edge now points elsewhere in the page", f"{len(moved)} of {len({s for s, _ in into})}")
    case.must("the old section id is gone", sec not in env.nodes() and not [e for e in now if e[1] == sec])


def test_cc_02_heading_reworded(case, make_env):
    env = make_env("K")
    text = re.sub(r"(#+ )DNS Subdomain Names", r"\1DNS Subdomain Name Rules", env.read(NAMES))
    plan = env.plan({NAMES: text})
    add, _, rem = diff_of(plan, NAMES)
    case.must("one section removed, one added", len(add) == len(rem) == 1, (add, rem))
    anchor_case(case, env, text, "dns-subdomain-names")
    case.must("the new section waits for DEPENDS", any("rules" in s for s in env.svc.state().pending_sections))
    case.done()


PARAPHRASE = [
    ("Each init container must complete successfully before the next one starts.",
     "The next init container starts only after the one before it has finished successfully.",
     "Each init container must not complete successfully before the next one starts."),
    ("Init containers always run to completion.", "Init containers run until they complete, always.",
     "Init containers never run to completion."),
    ("Pods are allowed to share volumes.", "Sharing volumes is permitted for Pods.",
     "Pods are not allowed to share volumes."),
    ("Backups run before each upgrade.", "Every upgrade is preceded by a backup.", "Backups run after each upgrade."),
    ("The quota is at least 10 days.", "The quota is 10 days or more.", "The quota is at most 10 days."),
    ("TLS is enabled by default.", "By default, TLS is on.", "TLS is disabled by default."),
    ("The limit applies to every namespace.", "All namespaces are subject to the limit.",
     "The limit applies to no namespace."),
    ("Only admins can delete a job.", "Deleting a job is reserved to admins.", "Only admins cannot delete a job."),
    ("Logs are kept for 30 days.", "Logs are retained during 30 days.", "Logs are kept for 3 days."),
    ("The API accepts requests without a token.", "No token is needed to call the API.",
     "The API rejects requests without a token."),
]  # fmt: skip


def meaning_case(case, make_env, which):
    env = make_env()
    base = env.read(INIT)
    same = []
    for old, para, flip in PARAPHRASE:
        text = base if old in base else add_sentence(base, old)
        e = make_env() if old not in base else env
        if old not in base:
            e.up({INIT: text})
        refs = e.refs()
        a, b = e.plan({INIT: edit_once(text, old, para)}), e.plan({INIT: edit_once(text, old, flip)})
        da, db = diff_of(a, INIT), diff_of(b, INIT)
        if len(da[1]) != 1 or da[0] or da[2] or da != db:
            case.must(f"one section changed: {old}", False, (da, db))
        same.append(a["warnings"] == b["warnings"])
        if which == "CC-03":
            e.up({INIT: edit_once(text, old, para)})
            case.must("REFERENCES unchanged", e.refs() == refs)
    return same


@pytest.mark.slow
def test_cc_03_paraphrase(case, make_env):
    meaning_case(case, make_env, "CC-03")
    case.gap("the change is marked as equivalent in meaning (Q10)", False, "only 'changed'; 10/10 pairs")
    case.done()


def test_cc_04_meaning_reversed(case, make_env):
    same = meaning_case(case, make_env, "CC-04")
    case.gap("a reversal is told apart from a paraphrase (Q10)", not any(same), f"identical output for {sum(same)}/10")
    case.done()


def test_cc_05_numbers_dates_units(case, make_env):
    env = make_env("K")
    text = env.read(MEM)
    n = text.count("512Mi")
    plan = env.plan({MEM: text.replace("512Mi", "512Gi")})
    want = {env.rel(k).split("#", 1)[1] for k, v in env.nodes().items()
            if v["node_type"] == "Section" and env.rel(v["doc_id"]) == MEM and "512Mi" in (v["text"] or "")}  # fmt: skip  # noqa: E501
    case.must(f"exactly the sections that held the value changed ({n} places)", diff_of(plan, MEM) == (set(), want, set()),  # noqa: E501
              (diff_of(plan, MEM), want))  # fmt: skip
    env.up({MEM: text.replace("512Mi", "512Gi")})
    case.must(
        "new value found, old one gone from the page", MEM in env.search("512Gi") and MEM not in env.search("512Mi")
    )
    page = "# Rules\n\n## Date\n\nFrom 2026-01-31.\n\n## Share\n\nAt 10%.\n\n## Wait\n\nWait 30 s.\n"
    env.up({"rules.md": page})
    for old, new, sec in (("2026-01-31", "2026-01-13", "date"), ("10%", "1.0%", "share"), ("30 s", "30 m", "wait")):
        d = diff_of(env.plan({"rules.md": page.replace(old, new)}), "rules.md")
        case.must(f"{old} -> {new}: only its section", d[1] and all(x.endswith(sec) for x in d[1]) and not d[0], d)
    case.done()


def test_cc_06_one_fact_in_a_long_page(case, make_env):
    env = make_env("K")
    dest, text, exp = event("syn-f414a5a73fc1c6b9-superseding")
    old, new = exp["fact"]["old_value"], exp["fact"]["new_value"]
    before = env.read(dest)
    env_plan = env.plan({dest: text})
    changed = diff_of(env_plan, dest)
    env.up({dest: text})
    body = {k: v["text"] or "" for k, v in env.nodes().items() if env.rel(v["doc_id"]) == dest}
    differ = {k.split("#", 1)[1] for k, v in body.items() if "#" in k and v not in before and new in v}
    case.must("every section with the new value is in the diff", differ <= changed[0] | changed[1], (differ, changed))
    flag = [p.removeprefix("kubernetes/docs/") for p in exp["must_flag_documents"]]
    told = [p for p in flag if any(p in w for w in env_plan["warnings"])]
    case.gap("pages that still hold the old value are named (decision 78)", len(told) == len(flag),
             f"{len(told)}/{len(flag)} of {flag}; {old} -> {new}")  # fmt: skip
    case.done()


def test_cc_07_sections_swapped(case, make_env):
    env = make_env()
    head, b = h2_blocks(env.read(LIFE))
    b[1], b[4] = b[4], b[1]
    text = head + "".join(b)
    old = env.content()
    secs = lambda: [k for k, n in env.nodes().items() if n["node_type"] == "Section" and env.rel(n["doc_id"]) == LIFE]  # noqa: E731
    order = lambda: sorted(secs(), key=lambda k: env.nodes()[k]["order"])  # noqa: E731
    win = lambda o: {tuple(sorted((a, c))) for i, a in enumerate(o) for c in o[i + 1 : i + 6]}  # noqa: E731
    w0 = win(order())
    plan = env.plan({LIFE: text})
    case.must("no section added, changed or removed", diff_of(plan, LIFE) == (set(), set(), set()), diff_of(plan, LIFE))
    case.gap("the plan says the order changed (Q6)", says(plan, "order"), plan["warnings"])
    env.up({LIFE: text})
    case.must("ids and texts are the same", env.content() == old)
    lost = len(w0 - win(order()))
    case.gap("the state does not claim DEPENDS is complete when G3 pairs changed (Q6)",
             not lost or env.svc.state().kb_state != "in_sync", f"{lost} of {len(w0)} pairs left the window; "
             f"state {env.svc.state().kb_state}")  # fmt: skip
    case.done()


def test_cc_08_format_only(case, make_env):
    env = make_env("K")
    page = "tasks/administer-cluster/topology-manager.md"
    raw = (env.docs / page).read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    n0 = len(env.records())
    for what, data in (("CRLF", lf.replace(b"\n", b"\r\n")), ("LF", lf), ("BOM", b"\xef\xbb\xbf" + lf),
                       ("trailing space", BODY_SPACE(lf))):  # fmt: skip
        plan = env.plan({page: data})
        case.must(f"{what}: no section differs", diff_of(plan, page) == (set(), set(), set()), diff_of(plan, page))
        case.gap(f"{what}: labelled format-only (Q6)", says(plan, "format"), plan["warnings"])
        env.up({page: data})
    case.note("versions created by four format-only uploads", len(env.records()) - n0)
    case.must("old bytes kept", not env.broken_invariants(), env.broken_invariants())
    case.done()


def test_cc_09_metadata_only(case, make_env):
    env = make_env("E")
    p = "eip-7623.md"
    for field, value in (("status", "Withdrawn"), ("requires", "1559"), ("title", "Another title")):
        plan = env.plan({p: set_fm(env.read(p), **{field: value})})
        shown = bool(says(plan, field, "metadata")) or plan["sections"]["changed"] or plan["files"][0]["title"] == value
        case.bug(f"{field} changed: the plan shows it (H9, Q9)", shown, f"sections {plan['sections']}, "
                 f"warnings {plan['warnings'][:1]}")  # fmt: skip
    env.up({p: set_fm(env.read(p), status="Withdrawn")})
    doc = env.nodes()[env.svc.id_prefix + p]
    case.gap("the graph or a search can tell that the page is withdrawn (Q9)", "withdrawn" in str(doc).lower(),
             sorted(doc))  # fmt: skip
    case.done()


def test_cc_10_sections_added_removed_merged_split(case, make_env):
    env = make_env()
    head, b = h2_blocks(env.read(INIT))
    new = "## Extra\n\nZebra text.\n\n"
    i = next(i for i, x in enumerate(b) if x.startswith("## Understanding"))
    case.note("level-2 sections", len(b))
    d = diff_of(env.plan({INIT: head + "".join(b[:1]) + new + "".join(b[1:])}), INIT)
    case.must("add one", d[0] == {"extra"} and not d[1] and not d[2], d)
    d = diff_of(env.plan({INIT: head + "".join(b[:i] + b[i + 1 :])}), INIT)
    case.must("remove one (with its subsections)", not d[0] and all(x.startswith("understanding") for x in d[2]), d)
    merged_b = [x for x in b]
    second = merged_b.pop(1)
    merged_b[0] = merged_b[0].rstrip("\n") + "\n\n" + second.split("\n", 1)[1].replace("\n### ", "\n### ").lstrip("\n")
    merged = head + "".join(merged_b)
    d = diff_of(env.plan({INIT: merged}), INIT)
    case.must("merge two: the second id goes", "using-init-containers" in d[2], d)
    lost = set(paragraphs(env.read(INIT))) - set(paragraphs(merged)) - {"## Using init containers"}
    case.must("no paragraph lost in the merge", not lost, lost)
    det = next(x for x in b if x.startswith("## Detailed behavior"))
    ps = det.split("\n\n")
    split = det.replace("\n\n" + ps[3], "\n\n## Second half\n\n" + ps[3], 1)
    text = env.read(INIT).replace(det, split)
    d = diff_of(env.plan({INIT: text}), INIT)
    case.must("split one: a new id, the old one changed", "second-half" in d[0] and "detailed-behavior" in d[1], d)
    case.done()


def test_cc_11_translated(case, make_env):
    env = make_env()
    th = ("---\ntitle: การหยุดชะงัก\n---\n\nคู่มือสำหรับเจ้าของแอป\n\n## การหยุดชะงักโดยสมัครใจ\n\nก\n\n"
          "## การหยุดชะงักโดยไม่สมัครใจ\n\nข\n\n## งบการหยุดชะงัก\n\nค\n")  # fmt: skip
    plan = env.plan({DIS: th})
    case.bug("over the English page: warned (NEW-02)", says(plan, "keeps none"), plan["warnings"])
    anchored = [x for x in raw_links(env.docs, DIS) if "#" in x[1]]
    case.note("anchored links into the page", len(anchored))
    h = sha((env.docs / DIS).read_bytes())
    env.up({PODS + "disruptions-th.md": th})
    case.must("as its own page: the original is untouched", sha((env.docs / DIS).read_bytes()) == h)
    ids = [k for k in env.nodes() if "disruptions-th.md#" in k]
    case.must("Thai headings give distinct, readable ids", len(ids) == len(set(ids)) == 4
              and any("งบการหยุดชะงัก" in k for k in ids), ids)  # fmt: skip
    case.gap("the two languages are linked to each other (Q15)", False, "no relation is recorded")
    case.note("data", "written by the tester for this run, not a reviewed translation")
    case.done()


def test_cc_12_code_table_url(case, make_env):
    env = make_env()
    t = env.read(INIT)
    d = diff_of(env.plan({INIT: edit_once(t, "busybox:1.28", "busybox:1.29")}), INIT)
    case.must("one character in a code block", len(d[1]) == 1, d)
    page = "# T\n\n## Table\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n## Link\n\nSee [the page](/docs/concepts/workloads/pods/disruptions/).\n"  # noqa: E501
    env.up({PODS + "t.md": page})
    d = diff_of(env.plan({PODS + "t.md": page.replace("| 1 | 2 |", "| 1 | 3 |")}), PODS + "t.md")
    case.must("one table cell", len(d[1]) == 1, d)
    swap = page.replace("pods/disruptions/", "pods/pod-lifecycle/")
    plan = env.plan({PODS + "t.md": swap})
    d = diff_of(plan, PODS + "t.md")
    before = {e for e in env.refs() if "t.md#" in e[0]}
    case.bug(
        "a link target changed under the same words: the plan shows it",
        any(d),
        f"diff {d}, warnings {plan['warnings']}",
    )
    env.up({PODS + "t.md": swap})
    after = {e for e in env.refs() if "t.md#" in e[0]}
    case.must("the edge follows the new target", before != after and LIFE in str(after), after)
    case.done()


def test_cc_13_truncated_file(case, make_env):
    env = make_env("K")
    raw = (env.docs / VOLUMES).read_bytes()
    n_old = sum(env.rel(n["doc_id"]) == VOLUMES and n["node_type"] == "Section" for n in env.nodes().values())
    for pct in (10, 50, 90):
        cut = raw[: len(raw) * pct // 100].decode("utf-8", "ignore")
        plan = env.plan({VOLUMES: cut})
        removed = len(plan["files"][0]["sections"]["removed"])
        kind = case.bug if pct < 90 else case.gap
        kind(f"cut at {pct}%: a warning about lost sections (H2, Q3)", says(plan, "section", "truncat", "keeps none"),
             f"{removed}/{n_old} sections removed, warnings {plan['warnings'][:2]}")  # fmt: skip
        lost_anchor = [x for x in raw_links(env.docs, VOLUMES) if "#" in x[1]]
        case.note(
            f"cut at {pct}%: broken links reported / anchored links in",
            f"{len(plan['newly_broken_links'])}/{len(lost_anchor)}",
        )
    case.done()


def test_cc_14_heading_added_on_top(case, make_env):
    env = make_env()
    fm, body = split_fm(env.read(DIS))
    old = sorted(
        n["text"].split("\n", 1)[-1] for k, n in env.nodes().items() if "disruptions.md#" in k and "intro" not in k
    )
    refs = {(a, b) for a, b in env.refs() if "disruptions.md" in a + b}
    plan = env.plan({DIS: fm + "\n# Overview\n" + body})
    case.must("not called another document", not says(plan, "keeps none"), plan["warnings"])
    case.gap("told that sections moved, not changed (Q6)", says(plan, "moved"), diff_of(plan, DIS)[0])
    env.up({DIS: fm + "\n# Overview\n" + body})
    new = sorted(
        n["text"].split("\n", 1)[-1] for k, n in env.nodes().items() if "disruptions.md#" in k and "intro" not in k
    )
    case.must("every text is still there", set(old) <= set(new), set(old) - set(new))
    now = {(a, b) for a, b in env.refs() if "disruptions.md" in a + b}
    case.must("as many links resolve as before", len(now) == len(refs), (len(refs), len(now)))
    case.done()


# ------------------------------------------------------------------ versions


def test_vr_01_real_git_update(case, make_env):
    env = make_env("K")
    ev = [e for e in dev_events() if e["source"] == "git" and e["upload_as"] == UPDATE]
    done = 0
    for e in ev:
        dest, text, _ = event(e["event_id"])
        if not (env.docs / dest).exists():
            continue
        done += 1
        before = docs_sha256(env.docs)
        job = env.up({dest: text})
        rows = [r for r in env.records() if r.doc_id.endswith("/" + dest)]
        case.must(
            f"{dest}: v2 current, v1 in history", [r.is_current for r in rows] == [False, True] and rows[0].history_path
        )
        types = [x["edge_type"] for x in read_jsonl(env.cfg.layout.edges_version)
                 if x["source"].startswith(env.svc.id_prefix + dest)]  # fmt: skip
        case.must(
            f"{dest}: HAS_VERSION 2, SUPERSEDES 1", sorted(types) == ["HAS_VERSION", "HAS_VERSION", "SUPERSEDES"], types
        )
        case.must(f"{dest}: invariants", not env.broken_invariants(), env.broken_invariants())
        env.svc.rollback(job.job_id)
        case.must(f"{dest}: rollback", docs_sha256(env.docs) == before)
    case.must("dev git updates tried", done >= 4, done)
    case.done()


def test_vr_02_old_version_again(case, make_env):
    env = make_env()
    v1 = env.read(LIFE)
    env.up({LIFE: add_sentence(v1, "Zebra sentence.")})
    plan = env.plan({LIFE: v1})
    case.bug(
        "the plan says these bytes are version 1 (H3, Q4)",
        says(plan, "version 1", "earlier", "older"),
        plan["warnings"],
    )
    env.up({LIFE: v1})
    case.must("if it goes ahead it is v3 and v1, v2 stay readable", env.current(LIFE)[0].order == 3
              and not env.broken_invariants(), env.broken_invariants())  # fmt: skip
    case.must("v2's sentence is gone from search", not env.search("Zebra sentence"))
    case.done()


def version_pair(env, a, b):
    """Commit DIS with front matter `a`, then plan the edited page with front matter `b`."""
    base = env.read(DIS)
    env.up({DIS: set_fm(base, **a)})
    return env.plan({DIS: add_sentence(set_fm(base, **b), "Other text.")})


def test_vr_03_same_version_number_other_text(case, make_env):
    plan = version_pair(make_env(), {"version": "1.2"}, {"version": "1.2"})
    case.gap("version 1.2 twice with different text: warned (Q4)", says(plan, "1.2"), plan["warnings"])
    case.done()


def test_vr_04_version_and_date_disagree(case, make_env):
    for v2 in ({"version": "2.0", "date": "2025-01-01"}, {"version": "0.9", "date": "2026-12-01"}):
        plan = version_pair(make_env(), {"version": "1.0", "date": "2026-01-01"}, v2)
        case.gap(f"{v2}: warned (Q4)", says(plan, "version:", "date"), plan["warnings"])
    case.done()


def test_vr_05_only_the_edited_section(case, make_env):
    env = make_env()
    before = docs_sha256(env.docs)
    fm, _ = split_fm(env.read(LIFE))
    _, b = h2_blocks(env.read(LIFE))
    part = fm + "\n" + add_sentence(next(x for x in b if x.startswith("## Termination of Pods")), "Zebra.")
    plan = env.plan({LIFE: part})
    removed = diff_of(plan, LIFE)[2]
    case.bug(
        "the plan warns how many sections go (H2, Q3)",
        says(plan, "section"),
        f"{len(removed)} removed, {plan['warnings']}",
    )
    job = env.up({LIFE: part})
    left = sum(env.rel(n["doc_id"]) == LIFE and n["node_type"] == "Section" for n in env.nodes().values())
    case.note("sections before -> after; job status", f"{left + len(removed)} -> {left}; {job.status}")
    case.must("sections_removed lists every one (I2)", len(env.current(LIFE)[0].sections_removed) == len(removed) > 5)
    env.svc.rollback(job.job_id)
    case.must("rollback restores every byte", docs_sha256(env.docs) == before)
    case.done()


def test_vr_06_draft_over_final(case, make_env):
    env = make_env("E")
    p = "eip-7623.md"
    plan = env.plan({p: add_sentence(set_fm(env.read(p), status="Draft"), "Zebra.")})
    case.bug("Final -> Draft is shown before commit (Q4, Q9)", says(plan, "draft", "status"), plan["warnings"])
    case.done()


def test_vr_07_rollback_against_reupload(case, make_env):
    a, b = make_env(), make_env()
    v1, v2 = a.read(DIS), add_sentence(a.read(DIS), "Zebra.")
    job = a.up({DIS: v2})
    a.svc.rollback(job.job_id)
    b.up({DIS: v2})
    b.up({DIS: v1})
    case.must("same docs/ and graph", docs_sha256(a.docs) == docs_sha256(b.docs) and a.content() == b.content()
              and a.refs() == b.refs())  # fmt: skip
    case.must("history differs as designed", (a.current(DIS)[0].order, b.current(DIS)[0].order) == (1, 3))
    case.must("the job is rolled_back", a.svc.job(job.job_id).status == "rolled_back")
    case.done()


def test_vr_08_one_page_into_three(case, make_env):
    env = make_env()
    before = docs_sha256(env.docs)
    head, b = h2_blocks(env.read(LIFE))
    k = len(b) // 3
    parts = [head + "".join(b[:k]), "# Pod lifecycle: middle\n\n" + "".join(b[k : 2 * k]),
             "# Pod lifecycle: end\n\n" + "".join(b[2 * k :])]  # fmt: skip
    files = {PODS + f"lifecycle-{i}.md": t for i, t in enumerate(parts)}
    plan = env.plan(files, deletes=[(LIFE, PODS + "lifecycle-0.md")])
    broken = {(env.rel(x["doc_id"]), x["href"]) for x in plan["deletes"][0]["links_broken"]}
    case.must(
        "broken links = independent count",
        broken == set(raw_links(env.docs, LIFE)),
        broken ^ set(raw_links(env.docs, LIFE)),
    )
    lost = set(paragraphs(env.read(LIFE))) - {p for t in parts for p in paragraphs(t)}
    case.must("no paragraph lost (test data)", not lost, lost)
    case.gap(
        "text of the deleted page that is in no new page would be named (Q3)",
        says(plan, "text", "lost"),
        plan["warnings"],
    )
    job = env.up(files, deletes=[(LIFE, PODS + "lifecycle-0.md")])
    case.must("invariants", not env.broken_invariants(), env.broken_invariants())
    env.svc.rollback(job.job_id)
    case.must("rollback restores every byte", docs_sha256(env.docs) == before)
    case.done()


def test_vr_09_three_pages_into_one(case, make_env):
    env = make_env()
    olds = [EPH, INIT, DIS]
    raw = {x for o in olds for x in raw_links(env.docs, o) if x[0] not in olds}
    text = "# All about special containers\n\n" + "\n".join(split_fm(env.read(o))[1] for o in olds)
    dest = PODS + "combined.md"
    plan = env.plan({dest: text}, deletes=[(o, dest) for o in olds])
    broken = {(env.rel(x["doc_id"]), x["href"]) for d in plan["deletes"] for x in d["links_broken"]}
    case.must("broken links = independent count", broken == raw, broken ^ raw)
    env.up({dest: text}, deletes=[(o, dest) for o in olds])
    gone = [r for r in env.records() if any(r.doc_id.endswith(o) for o in olds)]
    case.must("each old page has replaced_by", all(r.replaced_by for r in gone), gone)
    ids = [k for k in env.nodes() if "combined.md#" in k]
    case.must(
        "repeated headings get their own ids", len(ids) == len(set(ids)) and any("~2" in k for k in ids), ids[-3:]
    )
    case.must("a paragraph of each page is found", all(env.search(q) == {dest} for q in
              ("Ephemeral containers differ", "Init containers always run", "eviction of a pod")),
              [env.search(q) for q in ("Ephemeral containers differ", "Init containers always run", "eviction of a pod")])  # fmt: skip  # noqa: E501
    case.must("invariants", not env.broken_invariants(), env.broken_invariants())
    case.done()


def test_vr_10_versions_out_of_order(case, make_env):
    env = make_env()
    base = env.read(DIS)
    v = {i: add_sentence(set_fm(base, version=f"{i}.0"), f"Release {i} zebra.") for i in (1, 2, 3)}
    warned = []
    for i in (3, 1, 2):
        warned.append(bool(says(env.plan({DIS: v[i]}), "version:", "older")))
        if i == 1:
            job = env.draft({DIS: v[i]})
            env.svc.plan(job)
            e = refused(lambda job=job: env.svc.commit(job))
            highest = env.search("Release 3 zebra")
        env.up({DIS: v[i]})
    case.bug(
        "going back from 3.0 to 1.0, and staying under 3.0 at 2.0, is warned (Q4)", warned[1] and warned[2], warned
    )
    case.bug("current is the highest version unless confirmed (Q4)", e is not None and highest, f"{e}; {highest}")
    case.done()


def test_vr_11_rollback_beyond_kept_snapshots(case, make_env):
    env = make_env()
    jobs = [env.up({PODS + f"n{i}.md": f"# N{i}\n\nText {i}.\n"}).job_id for i in range(6)]
    jobs.append(env.up({DIS: add_sentence(env.read(DIS), "Zebra.")}).job_id)
    ok = []
    for j in reversed(jobs):
        before = docs_sha256(env.docs)
        e = refused(lambda j=j: env.svc.rollback(j))
        ok.append(e is None)
        if e:
            case.must(
                "refused with 409 and a reason, nothing changed", e.status == 409 and docs_sha256(env.docs) == before, e
            )
            break
    case.must("exactly keep_snapshots (5) jobs roll back", ok == [True] * 5 + [False], ok)
    case.must("invariants", not env.broken_invariants(), env.broken_invariants())
    case.done()

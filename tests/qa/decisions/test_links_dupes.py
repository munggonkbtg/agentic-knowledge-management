"""DK-01..12 (duplicates and conflicts) and RF-01..13 (REFERENCES). What needs vectors, an LLM or Neo4j is in
test_live.py; here: what the upload itself detects, records and changes."""

from __future__ import annotations

import json
import re

from conftest import REPO
from depgraph_upload.store import docs_sha256
from qa.decisions.common import (
    KMS,
    NEW,
    PODS,
    add_sentence,
    dev_events,
    edit_once,
    event,
    raw_links,
    read_jsonl,
    refused,
    says,
    sha,
)

DIS, INIT, LIFE, EPH = (PODS + n for n in ("disruptions.md", "init-containers.md", "pod-lifecycle.md",
                                           "ephemeral-containers.md"))  # fmt: skip
NAMES, VOLUMES = "concepts/overview/working-with-objects/names.md", "concepts/storage/volumes.md"
RES = "tasks/administer-cluster/manage-resources/"


def test_dk_01_exact_copy_elsewhere(case, make_env):
    env = make_env()
    dst = "concepts/copy/ephemeral-containers.md"
    plan = env.plan({dst: env.read(EPH)})
    case.must("the plan names the original", says(plan, "same bytes as " + EPH), plan["warnings"])
    env.up({dst: env.read(EPH)})
    case.gap(
        "needs a confirmation (Q2)",
        False,
        f"two current copies; search returns {sorted(env.search('ephemeral containers api'))}",
    )
    case.done()


def test_dk_02_near_duplicate_pair(case, make_env):
    keep = {}
    a, b = "concepts/extend-kubernetes/extend-cluster.md", "concepts/extend-kubernetes/_index.md"

    def out(docs):
        keep["t"] = (docs / a).read_text(encoding="utf-8")
        (docs / a).unlink()

    env = make_env("K", edit=out)
    m = {x.path: x.reasons for x in env.matches("extend-cluster.md", keep["t"])}
    case.must("the near duplicate is suggested by its headings", "same_headings" in m.get(b, []), m)
    h = sha((env.docs / b).read_bytes())
    env.up({a: keep["t"]})
    case.must("created on its own, the other page untouched", sha((env.docs / b).read_bytes()) == h)
    case.done()


REWRITE = """# When workloads are interrupted

Operators sometimes take machines out of service, and machines sometimes fail. This page is for people who run
services that must survive both.

## Planned and unplanned outages

A crash of the hypervisor or a network split is unplanned. Emptying a machine for an upgrade is planned.

## Keeping enough replicas

Set a budget that states how many replicas may be away at once; the eviction service honours it.

## Who does what

The team that owns the machines and the team that owns the service are often different people.
"""


def test_dk_03_same_meaning_other_words(case, make_env):
    env = make_env()
    case.gap(
        "the rewritten page is linked to the one it repeats (Q10)", env.matches("outages.md", REWRITE), "no suggestion"
    )
    plan = env.plan({PODS + "outages.md": REWRITE})
    case.note("plan warnings", plan["warnings"])
    case.done()


RET = "---\ntitle: Log retention\n---\n\nLogs are kept for 30 days.\n\n## Exceptions\n\nAudit logs: 90 days.\n"


def test_dk_04_duplicates_inside_one_job(case, make_env):
    env = make_env()
    files = {"retention.md": RET, "retention-copy.md": RET, "retention-v2.md": RET.replace("30 days", "60 days")}
    plan = env.plan(files)
    case.bug("two files with the same bytes in the job are reported (H10)", says(plan, "same bytes"), plan["warnings"])
    case.bug(
        "two versions of one document in the job are reported (H10)",
        says(plan, "looks like", "similar"),
        plan["warnings"],
    )
    env.up(files)
    case.note("pages now current on one topic", sorted(env.search("log retention")))
    e = refused(lambda: env.plan({}))
    case.must("an empty job is refused", e)
    case.done()


def test_dk_05_sections_copied_into_a_new_page(case, make_env):
    env = make_env()
    heads = ("## Understanding init containers", "## Detailed behavior")
    t = env.read(INIT)
    part = "".join(t[t.index(h) : t.index("\n## ", t.index(h) + 3) + 1] for h in heads)
    page = {PODS + "guide.md": "# My guide\n\nOwn text.\n\n" + part}
    warned = env.plan(page)["warnings"]
    env.up(page)
    texts = {}
    for k, n in env.nodes().items():
        if n["node_type"] == "Section":
            texts.setdefault(n["text"], []).append(env.rel(k))
    dup = [v for v in texts.values() if len(v) > 1]
    case.note("sections held twice (independent count)", len(dup))
    case.gap(
        "the copied sections or their page are named (Q10)",
        any(INIT in w for w in warned),
        f"{len(dup)} copied; {warned}",
    )
    case.done()


def by_suffix(suffix, n=8):
    """Dev events of one kind, one per fact, in a fixed order."""
    ids = sorted(e["event_id"] for e in dev_events() if e["event_id"].endswith("-" + suffix))
    return ids[:: max(1, len(ids) // n)][:n]


def label_case(case, make_env, suffix):
    env = make_env("K")
    silent = 0
    ids = by_suffix(suffix)
    for eid in ids:
        dest, text, exp = event(eid)
        flag = [p.removeprefix("kubernetes/docs/") for p in exp.get("must_flag_documents", [])]
        before = docs_sha256(env.docs)
        job = env.draft({dest: text})
        plan = env.svc.plan(job).plan
        silent += not any(p in w for p in flag for w in plan["warnings"])
        for f in env.svc.job(job).files:
            if f.blocked_kinds():
                env.svc.override_file(job, f.file_id, "synthetic example")
                env.svc.plan(job)
        env.svc.commit(job)
        env.svc.run(job)
        after = docs_sha256(env.docs)
        case.must(f"{eid}: no other page changed by itself", {p for p in after if after[p] != before.get(p)} == {dest})
    return silent, len(ids)


def test_dk_06_conflicting_new_page(case, make_env):
    silent, n = label_case(case, make_env, "conflicting")
    case.gap(
        "the upload names a page it contradicts (decision 78)", silent == 0, f"silent for {silent} of {n} dev events"
    )
    case.done()


def test_dk_07_superseding_new_page(case, make_env):
    silent, n = label_case(case, make_env, "superseding-x")
    case.gap(
        "the upload names a page that keeps the old value (decision 78)", silent == 0, f"silent for {silent} of {n}"
    )
    case.done()


def test_dk_08_additive_is_not_flagged(case, make_env):
    env = make_env("K")
    n = likely = 0
    for eid in by_suffix("additive", 26):
        dest, text, _ = event(eid)
        n += 1
        likely += bool(says(env.plan({dest: text}), "looks like"))
    case.must("additive pages are mostly not called an update", likely <= n * 0.1, f"{likely}/{n} called an update")
    case.done()


def test_dk_09_contested_edits(case, make_env):
    rows = [r for r in read_jsonl(KMS / "kubernetes/eval/rq3/synthetic_events.jsonl") if r.get("contested")]
    split = json.loads((KMS / "kubernetes/eval/splits.json").read_text(encoding="utf-8"))["k8s_synthetic_events"]
    dev = sorted((r for r in rows if r["event_id"] in set(split["dev"])), key=lambda r: r["event_id"])
    case.note("contested events, all / dev", f"{len(rows)}/{len(dev)}")
    env = make_env("K")
    silent = n = 0
    for r in dev[:10]:
        dest = env.rel(r["trigger"]["doc_id"])
        if (env.docs / dest).exists():
            n += 1
            plan = env.plan({dest: r["trigger"]["new_content"]})
            silent += not says(plan, "conflict", "review", "value")
    case.must("contested dev edits tried", n > 0, n)
    case.gap(
        "an unexplained value change goes to review (Q5)",
        n and not silent,
        f"silent for {silent}/{n}; needs 2 people to judge",
    )
    case.done()


def test_dk_10_same_shape_other_subject(case, make_env):
    keep = {}
    a, b = RES + "cpu-default-namespace.md", RES + "memory-default-namespace.md"

    def out(docs):
        keep["t"] = (docs / a).read_text(encoding="utf-8")
        (docs / a).unlink()

    env = make_env("K", edit=out)
    job = env.svc.create().job_id
    f = env.svc.add_file(job, "cpu-default-namespace.md", keep["t"].encode())
    case.must("nothing is set for the uploader", f.upload_as is None and f.dest_path is None)
    case.note("suggestions", [(m.path, m.level, m.reasons) for m in f.matches])
    h = sha((env.docs / b).read_bytes())
    env.up({a: keep["t"]})
    case.must("the memory page is untouched", sha((env.docs / b).read_bytes()) == h)
    plan = env.plan({b: keep["t"]})
    case.bug("CPU text over the memory page is warned", says(plan, "keeps none", "right document"), plan["warnings"])
    case.done()


def test_dk_11_sources_of_different_authority(case, make_env):
    env = make_env()
    env.up({"hr/leave.md": "---\ntitle: Leave\nsource: HR\n---\n\nTen days.\n", "wiki/leave.md":
            "---\ntitle: Leave\nsource: team wiki\n---\n\nTwelve days.\n"})  # fmt: skip
    recs = [r for r in env.records() if "leave" in r.doc_id]
    case.gap("the source of a page is recorded (Q13)", "HR" in str(recs) + str([n for k, n in env.nodes().items() if "leave" in k]),  # noqa: E501
             "front matter `source` is in no record or node")  # fmt: skip
    case.note("data", "two made-up pages; real pages from different sources are still missing")
    case.done()


def test_dk_12_page_contradicts_itself(case, make_env):
    env = make_env("K")
    p = RES + "memory-default-namespace.md"
    plan = env.plan({p: edit_once(env.read(p), "512Mi", "512Gi")})
    case.must("only the edited section is in the diff", len(plan["files"][0]["sections"]["changed"]) == 1)
    case.gap("two values for one fact in the page are reported (Q10)", says(plan, "512"), plan["warnings"])
    case.done()


# ------------------------------------------------------------------ REFERENCES


def plan_links(env, rows):
    return {(env.rel(x["doc_id"]), x["href"]) for x in rows}


def test_rf_01_rename_the_most_linked_page(case, make_env):
    env = make_env("K")
    new = "concepts/storage/storage-volumes.md"
    raw, refs = raw_links(env.docs, VOLUMES), env.refs()
    plan = env.plan({new: env.read(VOLUMES)}, deletes=[(VOLUMES, new)])
    got = plan["deletes"][0]["links_broken"]
    case.note("raw links, pages; reported", f"{len(raw)}, {len({p for p, _ in raw})}; {len(got)}")
    case.must(
        "every broken link is listed, none invented", plan_links(env, got) == set(raw), plan_links(env, got) ^ set(raw)
    )
    job = env.up({new: env.read(VOLUMES)}, deletes=[(VOLUMES, new)])
    case.must("no edge to the old page", not [e for e in env.refs() if env.rel(e[1]).startswith(VOLUMES)])
    env.svc.rollback(job.job_id)
    case.must("rollback restores every edge", env.refs() == refs)
    case.done()


def moved_edges(env, act):
    """{(source, old target doc/section, new target)} for sources whose targets changed."""
    before = env.refs()
    act()
    after = env.refs()
    gone, come = before - after, after - before
    return {(s, t, t2) for s, t in gone for s2, t2 in come if s == s2}, gone - {
        (s, t) for s, t in gone for s2, _ in come if s == s2
    }


def test_rf_02_linked_heading_renamed(case, make_env):
    env = make_env()
    text = edit_once(env.read(LIFE), "## Termination of Pods {#pod-termination}", "## How Pods stop")
    plan = env.plan({LIFE: text})
    said = [x for x in plan_links(env, plan["newly_broken_links"]) if "pod-termination" in x[1]]
    moved, _ = moved_edges(env, lambda: env.up({LIFE: text}))
    other = [m for m in moved if DIS in m[0]]
    case.must(
        "the edge from disruptions.md moved to the top of the page", any(m[2].endswith("#_intro") for m in other), other
    )
    case.bug("the plan reports the link that lost its section (H5)", said, f"{len(other)} moved, {len(said)} reported")
    case.done()


def test_rf_03_linked_section_deleted(case, make_env):
    env = make_env("K")
    t = env.read(NAMES)
    i = t.index("DNS Subdomain Names")
    i = t.rindex("\n#", 0, i) + 1
    level = t[i : t.index(" ", i)]
    text = t[:i] + t[t.index(f"\n{level} ", i + 5) + 1 :]
    raw = raw_links(env.docs, NAMES, "dns-subdomain-names")
    plan = env.plan({NAMES: text})
    case.must("one section removed", len(plan["files"][0]["sections"]["removed"]) == 1, plan["files"][0]["sections"])
    case.bug("every link to it is reported (H5)", len(plan["newly_broken_links"]) >= len(raw) > 0,
             f"{len(plan['newly_broken_links'])} of {len(raw)} links from {len({p for p, _ in raw})} pages")  # fmt: skip  # noqa: E501
    case.done()


def test_rf_04_linked_page_arrives_later(case, make_env):
    env = make_env("M")
    refs = env.refs()
    plan = env.plan({"guide/old.md": "# Old\n\nText.\n"})
    case.must(
        "the waiting link is reported", plan_links(env, plan["newly_resolved_links"]) == {("guide/deploy.md", "old.md")}
    )
    job = env.up({"guide/old.md": "# Old\n\nText.\n"})
    new = env.refs() - refs
    case.must("its edge appears without sending deploy.md again", len(new) == 1 and len(env.current("guide/deploy.md")) == 1  # noqa: E501
              and env.current("guide/deploy.md")[0].order == 1, new)  # fmt: skip
    env.svc.rollback(job.job_id)
    case.must("rollback removes it", env.refs() == refs)
    case.done()


def wiki(docs):
    (docs / "README.md").write_text("# Handbook\n\nStart with [[Setup]].\n")


def test_rf_05_link_becomes_ambiguous(case, make_env):
    env = make_env("M", edit=wiki)
    case.must("[[Setup]] resolves at first", any("README" in a and "setup" in b for a, b in env.refs()), env.refs())
    plan = env.plan({"ops/install.md": "---\ntitle: Setup\n---\n\nText.\n"})
    case.must(
        "the plan's data has the link that breaks", len(plan["newly_broken_links"]) == 1, plan["newly_broken_links"]
    )
    case.bug("the plan's warnings say so", says(plan, "README", "break", "ambiguous"), plan["warnings"])
    web = "".join(p.read_text(encoding="utf-8") for p in (REPO / "web/src/upload").glob("*.tsx"))
    case.bug("the web panel shows it (H7)", "newly_broken_links" in web, "no component reads the field")
    case.done()


def test_rf_06_link_taken_by_a_new_page(case, make_env):
    env = make_env(
        "M",
        edit=lambda d: (d / "guide/archive.md").write_text(
            "---\ntitle: Archive\naliases: [old, /guide/old/]\n---\n\nOld text.\n"
        ),
    )
    (src,) = [(a, b) for a, b in env.refs() if "deploy.md" in a and "archive" in b] or [(None, None)]
    if src[0] is None:
        case.note("[old](old.md) does not resolve through an alias", "so try the same with a wikilink")
        env = make_env("M", edit=lambda d: [(d / "guide/archive.md").write_text("---\ntitle: Archive\naliases: [runbook]\n---\n\nOld text.\n"),  # noqa: E501
                                            (d / "README.md").write_text("# Handbook\n\nSee [[runbook]].\n")])  # fmt: skip  # noqa: E501
        case.must(
            "[[runbook]] goes to the alias", any("README" in a and "archive" in b for a, b in env.refs()), env.refs()
        )
        new = {"guide/runbook.md": "# Runbook\n\nNew text.\n"}
    else:
        new = {"guide/old.md": "# Old\n\nNew text.\n"}
    plan = env.plan(new)
    moved, lost = moved_edges(env, lambda: env.up(new))
    case.note("edges moved / lost", f"{sorted(moved)} / {sorted(lost)}")
    if moved:
        case.bug("the plan reports the link that changes its target (H6)", says(plan, "point", "target") or plan["newly_broken_links"],  # noqa: E501
                 f"{len(moved)} moved, warnings {plan['warnings']}")  # fmt: skip
    else:
        case.must(
            "a link that stopped resolving is reported",
            bool(lost) == bool(plan["newly_broken_links"]),
            plan["newly_broken_links"],
        )
    case.done()


def test_rf_07_misspelled_links(case, make_env):
    env = make_env("M")
    plan = env.plan({"guide/x.md": "# X\n\n[a](setpu.md), [[k8s]], [[Setp]].\n"})
    case.must("three unresolved, none guessed", len(plan["files"][0]["links_unresolved"]) == 3
              and plan["files"][0]["links_resolved"] == 0, plan["files"][0]["links_unresolved"])  # fmt: skip
    case.done()


def test_rf_08_name_shared_by_pages(case, make_env):
    def four(docs):
        for i, d in enumerate(("storage", "network", "security", "apps")):
            (docs / d).mkdir()
            (docs / d / "overview.md").write_text(f"# Overview {i}\n\nText.\n")

    env = make_env("M", edit=four)
    f = env.plan({"x.md": "# X\n\n[[overview]] and [[storage/overview]].\n"})["files"][0]
    case.must(
        "[[overview]] is ambiguous",
        [(x["href"], x["reason"]) for x in f["links_unresolved"]] == [("overview", "ambiguous")],
        f["links_unresolved"],
    )
    case.must("[[storage/overview]] resolves", f["links_resolved"] == 1, f["links_resolved"])
    case.done()


def test_rf_09_link_cycles(case, make_env):
    for c, page in (("K", "concepts/workloads/pods/pod-lifecycle.md"), ("E", "eip-5450.md")):
        env = make_env(c)
        docs = {(env.rel(a).split("#")[0], env.rel(b).split("#")[0]) for a, b in env.refs()}
        mutual = {tuple(sorted(x)) for x in docs if x[0] != x[1] and (x[1], x[0]) in docs}
        case.must(
            f"{c}: cycles exist, no self loop on a section",
            mutual and not [1 for a, b in env.refs() if a == b],
            len(mutual),
        )
        refs = env.refs()
        env.up({page: add_sentence(env.read(page), "Zebra.")})
        case.must(f"{c}: editing a page in a cycle keeps every edge", env.refs() == refs, env.refs() ^ refs)
    case.done()


def test_rf_10_links_to_a_version_or_a_deleted_page(case, make_env):
    env = make_env("M")
    f = env.plan({"x.md": "# X\n\n[a](guide/setup.md?v=1) [b](guide/setup@v0001.md)\n"})["files"][0]
    case.gap(
        "`setup.md?v=1` is not linked to the current version without a word (Q14)",
        f["links_resolved"] == 0,
        f"resolved {f['links_resolved']}",
    )
    env.up({"guide/new-setup.md": "# New setup\n\nText.\n"}, deletes=[("guide/setup.md", "guide/new-setup.md")])
    case.gap("links to a deleted page follow replaced_by or are marked in the graph (Q14)",
             any("new-setup" in b for _, b in env.refs()), "they end as unresolved")  # fmt: skip
    case.done()


def test_rf_11_links_that_are_not_links(case, make_env):
    env = make_env("M")
    t = ("# X\n\n```\n[a](guide/setup.md)\n```\n\n`[b](guide/setup.md)` \\[c](guide/setup.md)\n\n<!-- [d](guide/setup.md) -->\n\n"  # noqa: E501
         "[e](https://example.com/guide/setup/)\n")  # fmt: skip
    f = env.plan({"x.md": t})["files"][0]
    case.must("code, escape, comment, other host: no edge", f["links_resolved"] == 0, f["links_resolved"])
    many = "# Y\n\n" + "\n\n".join(
        f"[l{i}](https://docs.partner.example/guide/{p}/)" for i, p in enumerate(("setup", "deploy", "setup"))
    )
    plan = env.plan({"y.md": many})
    got = plan["files"][0]["links_resolved"]
    case.note("another site with 3 links whose paths exist here: edges", got)
    case.must(
        "if the host is taken for this site, the plan says so", not got or says(plan, "link rules"), plan["warnings"]
    )
    case.done()


def test_rf_12_named_but_not_linked(case, make_env):
    env = make_env("E")
    rows = [r for r in read_jsonl(KMS / "eips/eval/requires_edges.jsonl") if r["target_status"] == "in_dataset"]
    docs = {(env.rel(a).split("#")[0], env.rel(b).split("#")[0]) for a, b in env.refs()}
    key = lambda r: (r["source"].rsplit("/", 1)[-1], r["target"].rsplit("/", 1)[-1])  # noqa: E731
    linked = [key(r) in docs for r in rows if r["linked_in_body"]]
    # the label misses `[EIP-155]: ./eip-155.md` reference links, so a link is looked for in the page itself
    has_link = lambda a, b: re.search(rf"[(:]\s*\S*{re.escape(b)}", env.read(a), re.I)  # noqa: E731
    unlabelled = [key(r) for r in rows if not r["linked_in_body"]]
    bare = [k for k in unlabelled if not has_link(*k)]
    case.note("pairs the label calls not linked that do hold a reference link", len(unlabelled) - len(bare))
    case.note("requires pairs linked in the body that have an edge", f"{sum(linked)}/{len(linked)}")
    case.must(
        "no edge is made for a pair that has no link",
        not [b for b in bare if b in docs],
        f"{sum(b in docs for b in bare)}/{len(bare)}",
    )
    case.must(
        "linked pairs have their edge",
        sum(linked) >= 0.99 * len(linked),
        [key(r) for r in rows if r["linked_in_body"] and key(r) not in docs][:5],
    )
    case.done()


def test_rf_13_learned_link_rule_changes(case, make_env):
    def site(docs):
        for i, p in enumerate(("a", "b", "c")):  # 3 different pages must agree
            (docs / "guide" / f"{p}.md").parent.mkdir(exist_ok=True)
            (docs / "guide" / f"{p}.md").write_text(f"# G{p}\n\nText {p}.\n")
            (docs / f"p{i}.md").write_text(f"# P{i}\n\n[x](/docs/guide/{p}/)\n")

    env = make_env("M", edit=site)
    refs = env.refs()
    text = env.read("p0.md")
    case.must("3 links teach the rule", sum("/p" in "/" + env.rel(a) for a, _ in refs) >= 3, refs)
    plan = env.plan({}, deletes=[("p0.md", None)])
    case.must("warned that the rule changes", says(plan, "link rules"), plan["warnings"])
    case.must(
        "the two links that stop resolving are listed", len(plan["newly_broken_links"]) == 2, plan["newly_broken_links"]
    )
    env.up({}, deletes=[("p0.md", None)])
    env.up({"p0.md": text}, kind=NEW)
    case.must("sending the page back restores every edge", env.refs() == refs, env.refs() ^ refs)
    case.done()

"""ID-01..16 (which document a file is) and FM-01..07 (file formats)."""

from __future__ import annotations

import unicodedata
import zipfile
from io import BytesIO

from depgraph.upload.match import Library, find_matches
from depgraph.upload.store import docs_sha256
from regression.decisions.common import (
    NEW,
    PODS,
    UPDATE,
    add_sentence,
    asks,
    h2_blocks,
    raw_links,
    refused,
    says,
    set_fm,
    sha,
    split_fm,
    unconfirmed,
)

DIS, INIT, LIFE, EPH = (PODS + n for n in ("disruptions.md", "init-containers.md", "pod-lifecycle.md",
                                           "ephemeral-containers.md"))  # fmt: skip


def test_id_01_misspelled_name(case, make_env):
    env = make_env()
    text = add_sentence(env.read(DIS), "Zebra sentence.")
    m = env.matches("distruptions.md", text)
    case.must("the original is the first suggestion, likely", m and m[0].path == DIS and m[0].level == "likely", m[:1])
    plan = env.plan({PODS + "distruptions.md": text})
    case.must("the plan names the original page", says(plan, DIS), plan["warnings"])
    case.gap("a likely duplicate needs a confirmation (Q2)", unconfirmed(env, {PODS + "distruptions.md": text}))
    env.up({PODS + "distruptions.md": text})
    case.done()


def test_id_02_letter_case(case, make_env):
    env = make_env()
    before = docs_sha256(env.docs)
    for dest in (PODS + "Disruptions.md", DIS.replace("workloads", "Workloads")):
        e = refused(lambda d=dest: env.plan({d: add_sentence(env.read(DIS), "X.")}, kind=UPDATE))
        case.must(f"409 naming the existing path for {dest}", e and e.status == 409 and DIS in str(e), e)
    case.must("docs/ unchanged", docs_sha256(env.docs) == before)
    case.done()


def test_id_03_name_characters(case, make_env):
    env = make_env()
    text = add_sentence(env.read(INIT), "X.")
    for name in ("init_containers.md", "init containers.md", " init-containers.md", "init-containers!.md"):
        got: list = []
        e = refused(lambda n=name, g=got: g.extend(env.matches(n, text)))
        case.must(f"{name!r}: refused with a reason or suggests the page", e or (got and got[0].path == INIT), e or got)
    thai = "คู่มือน้ำ.md"
    nfd = unicodedata.normalize("NFD", thai)
    env.up({PODS + thai: "# น้ำ\n\nข้อความแรก\n"})
    env.up({PODS + nfd: "# น้ำ\n\nข้อความที่สอง\n"}, kind=UPDATE)
    pages = [p for p in docs_sha256(env.docs) if unicodedata.normalize("NFC", p).endswith(thai)]
    case.must("NFC and NFD names are one document", len(pages) == 1 and len(env.current(PODS + thai)) == 1, pages)
    case.done()


def test_id_04_renamed_same_bytes(case, make_env):
    env = make_env()
    new, text = PODS + "debug-containers.md", env.read(EPH)
    plan = env.plan({new: text})
    case.must("the plan says the bytes equal the original", says(plan, "same bytes as " + EPH), plan["warnings"])
    case.gap("a rename is offered (delete + replaced_by) (Q2)", says(plan, "rename", "delete"), plan["warnings"])
    moved = env.plan({new: text}, deletes=[(EPH, new)])
    broken = {(env.rel(x["doc_id"]), x["href"]) for x in moved["deletes"][0]["links_broken"]}
    case.must("links broken by the rename = independent count", broken == set(raw_links(env.docs, EPH)), broken)
    env.up({new: text}, deletes=[(EPH, new)])
    gone = [r for r in env.records() if r.doc_id.endswith(EPH)]
    case.must("the old page is deleted with replaced_by", gone[-1].deleted_at and gone[-1].replaced_by, gone[-1])
    case.must("only the new page is found", env.search("ephemeral containers api") == {new})
    case.must("invariants", not env.broken_invariants(), env.broken_invariants())
    case.done()


def test_id_05_other_subject_on_same_path(case, make_env):
    env = make_env("K")
    vol, sec = "concepts/storage/volumes.md", "concepts/configuration/secret.md"
    before, nodes = docs_sha256(env.docs), env.content()
    old = {k for k, n in env.nodes().items() if n["node_type"] == "Section" and env.rel(n["doc_id"]) == vol}
    plan = env.plan({vol: env.read(sec)})
    case.bug("warned: none of the old sections stay (NEW-02)", asks(plan, "R4"), plan["warnings"])
    # ids both pages have (`_intro`, `whats-next`) stay as "changed"; every other old section must be listed
    shared = old & {k.replace(sec, vol) for k in env.nodes() if env.rel(k).startswith(sec)}
    case.must("sections_removed = every old section whose id the new page lacks",
              set(plan["files"][0]["sections"]["removed"]) == old - shared, (len(old), sorted(shared)))  # fmt: skip
    # one link names an anchor the page never had (#csi-migration-5): it loses nothing
    anchored = [x for x in raw_links(env.docs, vol) if "#" in x[1] and "csi-migration-5" not in x[1]]
    case.bug("links into the vanished sections are reported", len(plan["newly_broken_links"]) >= len(anchored),
             f"{len(plan['newly_broken_links'])} reported, {len(anchored)} anchored links in")  # fmt: skip
    job_id = env.draft({vol: env.read(sec)})
    for f in env.svc.job(job_id).files:  # the page's own examples trip the secret scan
        env.svc.override_file(job_id, f.file_id, "public Kubernetes example")
    env.svc.plan(job_id)
    e = refused(lambda: env.svc.commit(job_id))
    case.gap("committing needs a confirmation (Q2)", e is not None and e.status == 409, e)
    env.svc.commit(job_id, "qa")
    job = env.svc.run(job_id)
    env.svc.rollback(job.job_id)
    case.must("rollback restores every byte", docs_sha256(env.docs) == before and env.content() == nodes)
    case.done()


def test_id_06_declared_type_against_path(case, make_env):
    for kind in (NEW, UPDATE):
        for dest in (LIFE, PODS + "brand-new.md"):
            env = make_env()
            exists = dest == LIFE
            text = "---\ntitle: Pod Lifecycle\n---\n\nReplacement text.\n\n## Pod lifetime\n\nShort.\n"
            plan = env.plan({dest: text}, kind=kind)
            clash = (kind == NEW) == exists
            case.must(f"{kind} on {'existing' if exists else 'new'} path: warned = {clash}",
                      bool(says(plan, f"marked {kind}")) == clash, plan["warnings"])  # fmt: skip
            old = env.read(dest) if exists else ""
            job = env.draft({dest: text}, kind=kind)
            env.svc.plan(job)
            e = refused(lambda job=job, env=env: env.svc.commit(job)) if kind == NEW and exists else None
            untouched = exists and env.read(dest) == old
            env.up({dest: text}, kind=kind)
            r = env.current(dest)[0]
            case.must("both types recorded", r.upload_as == kind and r.detected_as == (UPDATE if exists else NEW), r)
            if kind == NEW and exists:
                case.bug("new_knowledge never overwrites an existing page by itself (H4)",
                         e is not None and untouched, e)  # fmt: skip
    case.done()


def test_id_07_same_title_two_documents(case, make_env):
    keep = {}

    def out(docs):
        for n in ("eip-7703.md", "eip-8304.md"):
            keep[n] = (docs / n).read_text(encoding="utf-8")
            (docs / n).unlink()

    env = make_env("E", edit=out)
    for n, twin in (("eip-7703.md", "eip-7623.md"), ("eip-8304.md", "eip-7745.md")):
        m = {x.path: x for x in env.matches(n, keep[n])}
        case.must(f"{n}: suggests {twin} by title", twin in m and "same_title" in m[twin].reasons, m)
        case.must(f"{n}: no same_name claim", twin in m and "same_name" not in m[twin].reasons, m.get(twin))
        h = sha((env.docs / twin).read_bytes())
        env.up({n: keep[n]})
        case.must(f"{twin} untouched", sha((env.docs / twin).read_bytes()) == h and len(env.current(n)) == 1)
    case.done()


def test_id_08_known_suffixes(case, make_env):
    env = make_env()
    body = set_fm(add_sentence(env.read(DIS), "X."), title=None)  # the name alone must carry it
    head, blocks = h2_blocks(body)
    text = head + "\n## Something else\n\nText.\n"
    missed = []
    for s in ("-v2", "-v1.2", "-20270103", "-2027-01-03", "_final", " copy", "-old", " (1)", "(1)", "-v2-final"):
        m = env.matches(f"disruptions{s}.md", text)
        if not any(x.path == DIS for x in m):
            missed.append(s)
    case.must("every suffix of decision 95 finds the page", not [s for s in missed if s != "(1)"], missed)
    case.gap("`name(1).md`, the browser's download name, too (Q2)", "(1)" not in missed, missed)
    case.done()


def test_id_09_unknown_suffixes(case, make_env):
    env = make_env()
    src = env.read(DIS)
    texts = {
        "same title": add_sentence(src, "X."),
        "other title": set_fm(add_sentence(src, "X."), title="Handling outages"),
        "no title, other headings": set_fm(src, title=None).replace("## ", "## About "),
    }
    names = ("disruptions-revised", "Copy of disruptions", "disruptions - Copy", "disruptions-rev2",
             "disruptions-ฉบับแก้ไข")  # fmt: skip
    for what, text in texts.items():
        hit = [n for n in names if any(m.path == DIS for m in env.matches(n + ".md", text))]
        line = f"{len(hit)}/5; missed {[n for n in names if n not in hit]}"
        if what == "same title":
            case.must("same title: all five names find the page", len(hit) == 5, line)
        elif what == "other title":
            case.must("other title, same headings: all five", len(hit) == 5, line)
        else:
            case.gap(f"{what}: all five (Q2)", len(hit) == 5, line)
    case.done()


def test_id_10_similar_name_other_document(case, make_env):
    env = make_env("K")
    a, b = "tasks/configure-pod-container/assign-pods-nodes.md", "concepts/scheduling-eviction/assign-pod-node.md"
    job = env.svc.create().job_id
    f = env.svc.add_file(job, "assign-pods-nodes.md", env.read(a).encode())
    case.must("nothing is set for the uploader", f.upload_as is None and f.dest_path is None, f)
    lib = Library.from_corpus(env.cfg.corpus_dir, env.svc.id_prefix)
    likely = []
    for p in docs_sha256(env.docs):
        likely += [(p, m.path) for m in find_matches(p, env.read(p), lib, skip=p) if m.level == "likely"]
    pairs = {tuple(sorted(x)) for x in likely}
    case.note("leave-one-out false likely: uploads, distinct pairs", f"{len({p for p, _ in likely})}/416, {len(pairs)}")
    case.must("the known near-name pair is reported likely", tuple(sorted((a, b))) in pairs, sorted(pairs)[:4])
    two = make_env(edit=lambda d: (d / "policy-2025.md").write_text("# Leave 2025\n\nTen days.\n"))
    m = two.matches("policy-2026.md", "# Leave 2026\n\nTwelve days.\n")
    case.gap(
        "policy-2025 / policy-2026 not called the same document (Q2)", not [x for x in m if x.level == "likely"], m
    )
    case.done()


def test_id_11_same_name_in_folders(case, make_env):
    env = make_env("K")
    wrong, n = [], 0
    for name in ("overview.md", "certificates.md"):
        for p in (p for p in docs_sha256(env.docs) if p.endswith("/" + name)):
            n += 1
            m = env.matches(name, add_sentence(env.read(p), "X."))
            if not m or m[0].path != p:
                wrong.append((p, [x.path for x in m]))
    case.must("the right page is first", not wrong, f"{n - len(wrong)}/{n}; wrong {wrong}")
    case.done()


def test_id_12_wrong_folder(case, make_env):
    env = make_env("K")
    src, dst = "concepts/storage/persistent-volumes.md", "tasks/persistent-volumes.md"
    plan = env.plan({dst: add_sentence(env.read(src), "Zebra.")})
    case.must("the plan names the original path", says(plan, src), plan["warnings"])
    case.gap("needs a confirmation (Q2)", unconfirmed(env, {dst: add_sentence(env.read(src), "Zebra.")}))
    env.up({dst: add_sentence(env.read(src), "Zebra.")})
    case.done()


def test_id_13_index_page_without_title(case, make_env):
    env = make_env("K")
    for page, enough in (("tasks/tools/_index.md", True), ("setup/learning-environment/_index.md", False)):  # noqa: B007
        text = set_fm(env.read(page), title=None, no_list=None)
        heads = [x for x in split_fm(text)[1].split("\n") if x.startswith("#")]
        m = env.matches("_index.md", text)
        found = any(x.path == page for x in m)
        if len(heads) >= 3:
            case.must(f"{page}: {len(heads)} headings find it", found, m)
        else:
            case.gap(f"{page}: {len(heads)} headings: found, or told the evidence is thin (Q2)", found, m)
    case.done()


def test_id_14_more_than_three_candidates(case, make_env):
    heads = ["Quota rules", "Quota limits", "Quota owners", "Quota review", "Quota appeal"]

    def pages(docs):
        for i, n in enumerate(("aaa-one", "bbb-two", "ccc-three", "ddd-four", "eee-five")):
            own = heads if n == target else [*heads[:4], f"Only {i}"]
            (docs / f"{n}.md").write_text(f"# {n}\n\n" + "".join(f"## {h}\n\nText {i}.\n\n" for h in own))

    for target in ("aaa-one", "eee-five"):
        env = make_env("K", edit=pages)  # a heading held by 5 of 6 pages would count as common
        m = env.matches("unrelated-name.md", "".join(f"## {h}\n\nNew text.\n\n" for h in heads))
        case.must(f"best evidence ({target}) is first whatever its path", m and m[0].path == f"{target}.md", m)
        case.gap("says that more than three pages match (Q2)", len(m) != 3, f"{len(m)} shown of 5")
    case.done()


def test_id_15_file_replaced_under_same_row(case, make_env):
    env = make_env()
    job = env.svc.create().job_id
    f = env.svc.add_file(job, "init-containers.md", add_sentence(env.read(INIT), "X.").encode())
    env.svc.update_file(job, f.file_id, upload_as=UPDATE, dest_path=INIT)
    env.svc.plan(job)
    g = env.svc.add_file(job, "disruptions.md", add_sentence(env.read(DIS), "Y.").encode(), file_id=f.file_id)
    j = env.svc.job(job)
    case.must("the old plan is dropped", j.status == "draft" and j.plan is None, j.status)
    case.must("suggestions are for the new bytes", g.matches and g.matches[0].path == DIS, g.matches)
    plan = env.svc.plan(job).plan
    case.bug("the plan warns that the target is another document (NEW-02)", asks(plan, "R4"), plan["warnings"])
    secret = "password: " + "x9" * 8
    k = env.svc.create().job_id
    s = env.svc.add_file(k, "a.md", f"# A\n\n{secret}\n".encode())
    env.svc.override_file(k, s.file_id, "false alarm")
    s2 = env.svc.add_file(k, "a.md", f"# A\n\nnew {secret}z\n".encode(), file_id=s.file_id)
    case.must("an override does not survive new bytes", s2.override is None and s2.blocked_kinds(), s2.override)
    case.done()


def test_id_16_evidence_points_three_ways(case, make_env):
    env = make_env()
    title_b = next(x for x in env.read(INIT).split("\n") if x.startswith("title:"))[7:]
    text = set_fm(env.read(LIFE), title=title_b)
    m = {x.path: x.reasons for x in env.matches("disruptions-v2.md", text)}
    case.must("content, title and name owners are all shown", {LIFE, INIT, DIS} <= set(m), m)
    case.must("each with its own reason", "same_headings" in m.get(LIFE, []) and "same_title" in m.get(INIT, [])
              and "same_name" in m.get(DIS, []), m)  # fmt: skip
    case.done()


# ------------------------------------------------------------------ formats


def _left(env, job):
    d = env.svc.kb.job(job).incoming
    return list(d.iterdir()) if d.exists() else []


def test_fm_01_pdf_and_docx(case, make_env):
    env = make_env("M")
    docx = BytesIO()
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", "<w:t>Leave policy</w:t>")
    for name, data in (("policy.pdf", b"%PDF-1.4\nLeave policy\n%%EOF"), ("policy.docx", docx.getvalue())):
        job = env.svc.create().job_id
        e = refused(lambda j=job, n=name, d=data: env.svc.add_file(j, n, d))
        case.must(f"{name}: 415 that names .md", e and e.status == 415 and ".md" in str(e), e)
        case.must(f"{name}: nothing left in incoming/", not _left(env, job), _left(env, job))
    case.done()


def test_fm_02_pdf_named_md(case, make_env):
    env = make_env("M")
    job = env.svc.create().job_id
    e = refused(lambda: env.svc.add_file(job, "report.md", b"%PDF-1.4\n\x00\xff\xfe stream"))
    case.must("binary PDF refused", e and e.status == 415, e)
    ascii_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    e = refused(lambda: env.svc.add_file(job, "report.md", ascii_pdf))
    case.bug("an all-ASCII PDF named .md is refused", e, "accepted as markdown")
    if not e:
        env.up({"report.md": ascii_pdf})
        case.bug("PDF operators stay out of the graph", not env.search("/Type /Catalog"), env.search("/Type /Catalog"))
    case.done()


def test_fm_03_other_markdown_extensions(case, make_env):
    env = make_env("M")
    for n in ("setup.markdown", "setup.mdx"):
        e = refused(lambda n=n: env.matches(n, "# A\n"))
        case.must(f"{n}: 415 naming .md", e and e.status == 415 and ".md" in str(e), e)
    case.must(".MD accepted", refused(lambda: env.matches("setup2.MD", "# A\n")) is None)
    case.done()


def test_fm_04_thai_encodings(case, make_env):
    env = make_env("M")
    text = "# คู่มือการลา\n\nพนักงานลาได้ปีละสิบวัน\n"
    for enc in ("tis-620", "utf-16-le", "utf-16"):
        e = refused(lambda c=enc: env.matches("leave.md", text.encode(c)))
        case.must(f"{enc}: 415", e and e.status == 415, e)
        case.gap(f"{enc}: the message says how to fix it", e and "save" in str(e).lower(), e)
    env.up({"leave.md": text.encode("utf-8-sig")})
    titles = [n["heading_path"][0] for n in env.nodes().values() if n["doc_id"].endswith("leave.md")]
    case.must("BOM accepted and not in the title", titles and all("﻿" not in t for t in titles), titles[:2])
    case.must("Thai text is found", env.search("ปีละสิบวัน") == {"leave.md"})
    case.done()


def test_fm_05_emptied_document(case, make_env):
    env = make_env()
    fm, body = split_fm(env.read(DIS))
    heads = "\n\n".join(x for x in body.split("\n") if x.startswith("## "))
    for what, text in (("front matter only", fm), ("headings without text", fm + "\n" + heads + "\n")):
        plan = env.plan({DIS: text})
        s = plan["files"][0]["sections"]
        case.bug(f"{what}: warned before commit (Q3)", plan["warnings"] and says(plan, "keeps none", "section", "empty"),  # noqa: E501
                 f"removed {len(s['removed'])}, changed {len(s['changed'])}, warnings {plan['warnings']}")  # fmt: skip
    e = refused(lambda: env.matches("a.md", " \n\t\n"))
    case.must("blank file refused", e and e.status == 422 or e and e.status == 400, e and e.status)
    case.done()


def test_fm_06_limits(case, make_env):
    env = make_env("M")
    mb5 = 5 * 1024 * 1024
    for d, ok in ((-1, True), (0, True), (1, False)):
        e = refused(lambda d=d: env.matches("big.md", b"# a\n" + b"x" * (mb5 + d - 4)))
        case.must(f"file of 5 MB{d:+d}: accepted={ok}", (e is None) == ok and (ok or e.status == 413), e)
    job = env.svc.create().job_id
    for i in range(50):
        env.svc.add_file(job, f"p{i}.md", b"# a\n")
    e = refused(lambda: env.svc.add_file(job, "p50.md", b"# a\n"))
    case.must("51st file refused, 50 kept", e and e.status == 413 and len(env.svc.job(job).files) == 50, e)
    job = env.svc.create().job_id
    for i in range(10):
        e = refused(lambda i=i: env.svc.add_file(job, f"q{i}.md", b"# a\n" + b"x" * (mb5 - 4)))
        case.must(f"10 x 5 MB: file {i + 1} accepted", e is None, e)
    e = refused(lambda: env.svc.add_file(job, "q10.md", b"x"))
    case.must("one byte over 50 MB refused, 10 kept", e and e.status == 413 and len(env.svc.job(job).files) == 10, e)
    case.done()


def test_fm_07_broken_front_matter(case, make_env):
    env = make_env()
    src = env.read(INIT)
    unquoted = set_fm(src, title='"Init Containers')
    unclosed = src.replace("\n---\n", "\n", 1)
    for what, text in (("open quote in title", unquoted), ("no closing ---", unclosed)):
        plan = env.plan({INIT: text})
        case.gap(f"{what}: the plan says front matter was not read (Q9)", says(plan, "front matter", "yaml"),
                 f"title now {plan['files'][0]['title']!r}; warnings {len(plan['warnings'])}")  # fmt: skip
    env.up({INIT: unclosed})
    leaked = env.search("content_type: concept")
    case.gap("no front matter line becomes page text (Q9)", INIT not in leaked, leaked)
    case.done()

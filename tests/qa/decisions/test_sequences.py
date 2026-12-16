"""ST-01..10 (many steps) and CR-01..08 (two people, failures, recovery)."""

from __future__ import annotations

import os
import random
import shutil
import threading
import time
from typing import Any

import httpx
import pytest

from depgraph.core.errors import LLMError
from depgraph.g4_depends_cross import run_g4
from depgraph.shared import llm
from depgraph.shared.files import write_jsonl
from depgraph.shared.schemas import Edge, edge_id
from depgraph_upload import service as service_mod
from depgraph_upload import store
from depgraph_upload.service import StageFailed
from depgraph_upload.store import docs_sha256
from qa.decisions.common import (
    NEW,
    PODS,
    Env,
    add_sentence,
    edit_once,
    h2_blocks,
    read_jsonl,
    refused,
    says,
    sha,
    tree_size,
)
from qa.harness import kb_picture, make_service
from qa.test_upload_crash_matrix import boom_after, process_died
from test_stages import FakeServer, g4_inputs, llm_server, run_cfg  # noqa: F401 - fixtures

DIS, INIT, LIFE, EPH, IDX = (PODS + n for n in ("disruptions.md", "init-containers.md", "pod-lifecycle.md",
                                                "ephemeral-containers.md", "_index.md"))  # fmt: skip


def fake_depends(env: Env) -> None:
    """The DEPENDS round without an LLM: every section depends on the next one of its page."""

    def g3() -> None:
        by_doc: dict[str, list[dict[str, Any]]] = {}
        for n in env.nodes().values():
            if n["node_type"] == "Section":
                by_doc.setdefault(n["doc_id"], []).append(n)
        rows = []
        for secs in by_doc.values():
            secs.sort(key=lambda n: n["order"])
            for a, b in zip(secs, secs[1:], strict=False):
                s, t = a["node_id"], b["node_id"]
                rows.append(Edge(edge_id=edge_id("DEPENDS", s, t), source=s, target=t, edge_type="DEPENDS",
                                 run_id=env.cfg.run_id, method="llm_counterfactual", cross_document=False,
                                 attrs={"evidence_source": "q", "evidence_target": "q"}))  # fmt: skip
        write_jsonl(env.cfg.layout.edges_depends_within, rows, Edge, "edge_id")

    env.runner.before["g3"] = g3


def depends(env: Env) -> set[tuple[str, str]]:
    return {(e["source"], e["target"]) for e in read_jsonl(env.cfg.layout.edges_depends_within)}


def test_st_01_life_of_a_document(case, make_env):
    """A = pod-lifecycle, B = disruptions (links to A); a renamed page breaks B's link until the old path is back."""
    env = make_env(edit=lambda d: [(d / x).unlink() for x in (LIFE, DIS)])
    src = make_env()
    a, b = src.read(LIFE), src.read(DIS)
    moved, old = PODS + "lifecycle.md", PODS + "pod-lifecycle-old.md"
    b_to = lambda page: any(env.rel(s).startswith(DIS) and env.rel(t).startswith(page) for s, t in env.refs())  # noqa: E731
    jobs = []
    steps = [
        ("1 add A", lambda: env.up({LIFE: a}), lambda: not b_to(LIFE)),
        ("2 add B -> A", lambda: env.up({DIS: b}), lambda: b_to(LIFE)),
        ("3 rename A", lambda: env.up({moved: a}, deletes=[(LIFE, moved)]), lambda: not b_to(LIFE) and not b_to(moved)),
        ("4 update A", lambda: env.up({moved: add_sentence(a, "Zebra.")}), lambda: env.search("Zebra.") == {moved}),
        ("5 old A, new name", lambda: env.up({old: a}), lambda: {moved, old} <= env.search("Pod phase")),
        ("6 delete A", lambda: env.up({}, deletes=[(moved, None)]), lambda: not env.search("Zebra.")),
        ("7 A again at its first path", lambda: env.up({LIFE: a}, kind=NEW), lambda: b_to(LIFE) and env.current(LIFE)[0].order == 2),  # noqa: E501
    ]  # fmt: skip
    warned5 = None
    for name, act, ok in steps:
        before = docs_sha256(env.docs)
        if name.startswith("5"):
            warned5 = env.plan({old: a})["warnings"]
        jobs.append((act().job_id, before))
        bad = env.broken_invariants(rebuild=True)
        case.must(f"{name}: expected edges, versions, search", ok())
        case.must(f"{name}: I1, I3, I5, I6", not bad, bad)
    case.must("step 5 is warned", any(moved in w for w in warned5), warned5)
    done = 0
    for j, before in reversed(jobs):
        if refused(lambda j=j: env.svc.rollback(j)):
            break
        done += 1
        case.must(
            f"rollback {done}: docs/ as before that step",
            docs_sha256(env.docs) == before and not env.broken_invariants(),
        )
    case.must("the five newest steps roll back", done == 5, done)
    case.done()


def pages_of(env: Env) -> dict[str, str]:
    return {p: env.read(p) for p in docs_sha256(env.docs)}


def only_index(docs):
    for p in list((docs / PODS).glob("*.md")):
        if p.name != "_index.md":
            p.unlink()


def test_st_02_order_of_uploads(case, make_env):
    full = make_env()
    files = {k: v for k, v in pages_of(full).items() if k != IDX}
    rng = random.Random(13)
    bad = 0
    for _ in range(20):
        order = list(files)
        rng.shuffle(order)
        env = make_env(edit=only_index)
        for p in order:
            env.up({p: files[p]})
        bad += env.content() != full.content() or env.refs() != full.refs()
        shutil.rmtree(env.base)
    case.must("20 random orders give one graph", bad == 0, f"{bad}/20 differ")
    case.done()


def test_st_03_one_by_one_batch_rebuild(case, make_env):
    full = make_env()
    files = {k: v for k, v in pages_of(full).items() if k != IDX}
    one, batch = make_env(edit=only_index), make_env(edit=only_index)
    for p, t in files.items():
        one.up({p: t})
    batch.up(files)
    case.must("one by one = batch = full build", one.content() == batch.content() == full.content()
              and one.refs() == batch.refs() == full.refs())  # fmt: skip
    case.must("and equal to a rebuild", not one.rebuild_diff() and not batch.rebuild_diff(), one.rebuild_diff())
    case.done()


def test_st_04_same_file_100_times(case, make_env):
    env = make_env()
    n, size = len(env.records()), tree_size(env.svc.kb.kb)
    for _ in range(100):
        job = env.draft({DIS: env.read(DIS)})
        env.svc.plan(job)
        if not refused(lambda job=job: env.svc.commit(job)):
            case.must("commit refused", False, job)
    case.must("no version added", len(env.records()) == n)
    grown = tree_size(env.svc.kb.kb) - size
    case.note("job folders left; growth", f"{len(env.svc.jobs())}; {grown / 1024 / 100:.0f} KB per attempt")
    case.gap("abandoned plans are cleaned up", len(env.svc.jobs()) < 100, f"{len(env.svc.jobs())} jobs stay `planned`")
    case.done()


def test_st_05_back_and_forth_100_times(case, make_env):
    env = make_env()
    a, b = env.read(DIS), add_sentence(env.read(DIS), "Zebra.")
    refs = env.refs()
    for i in range(100):
        env.up({DIS: b if i % 2 == 0 else a})
        if i % 10 == 9:
            bad = env.broken_invariants()
            case.must(f"round {i + 1}: invariants, edges", not bad and env.refs() == refs, bad)
    orders = [r.order for r in env.records() if r.doc_id.endswith(DIS)]
    case.must("versions 1..101 without a gap", orders == list(range(1, 102)), orders[-3:])
    case.must("equal to a rebuild", not env.rebuild_diff(), env.rebuild_diff())
    case.done()


@pytest.mark.slow
def test_st_06_hundreds_of_random_updates(case, make_env):
    """QA_ST06=500 for the full run of the plan; 40 by default."""
    total = int(os.environ.get("QA_ST06", "40"))

    def concepts(docs):
        for p in list(docs.iterdir()):
            if p.name != "concepts":
                shutil.rmtree(p) if p.is_dir() else p.unlink()

    env = make_env("K", edit=concepts)
    rng, last, t0, done = random.Random(13), None, time.time(), {}
    for i in range(1, total + 1):
        pages = sorted(docs_sha256(env.docs))
        p = rng.choice(pages)
        op = rng.choice(["edit", "edit", "edit", "heading", "add", "delete", "rollback"])
        if op == "rollback" and last:
            env.svc.rollback(last)
            last = None
        else:
            if op == "add":
                args: tuple[Any, ...] = (
                    {f"concepts/qa/n{i}.md": f"# Note {i}\n\nSee [a page](/docs/{p[:-3]}/).\n\n## Part\n\nText {i}.\n"},
                )
            elif op == "delete":
                args = ({}, [(p, None)])
            elif op == "heading" and h2_blocks(env.read(p))[1]:
                head, blocks = h2_blocks(env.read(p))
                blocks[0] = blocks[0].replace("## ", f"## R{i} ", 1)
                args = ({p: head + "".join(blocks)},)
            else:
                op, args = "edit", ({p: env.read(p).rstrip("\n") + f"\n\nEdit {i}.\n"},)
            job = env.draft(*args)
            env.svc.plan(job)
            for f in env.svc.job(job).files:
                if f.blocked_kinds():
                    env.svc.override_file(job, f.file_id, "public Kubernetes example")
                    env.svc.plan(job)
            env.svc.commit(job, "qa")
            env.svc.run(job)
            last = job
        done[op] = done.get(op, 0) + 1
        if i % 50 == 0 or i == total:
            bad = env.broken_invariants(rebuild=True)
            case.must(f"after {i} updates: no drift from a rebuild, invariants hold", not bad, bad)
    case.note(
        "updates; seconds each; _kb size",
        f"{done}; {(time.time() - t0) / total:.1f}; {tree_size(env.svc.kb.kb) / 1e6:.0f} MB",
    )
    case.done()


def test_st_07_upload_rollback_upload(case, make_env):
    a, b = make_env(), make_env()
    text = add_sentence(a.read(INIT), "Zebra.")
    a.up({INIT: text})
    b.svc.rollback(b.up({INIT: text}).job_id)
    b.up({INIT: text})
    strip = lambda e: [r.model_dump(exclude={"created_at", "job_id", "history_path"}) for r in e.records()]  # noqa: E731
    case.must("same docs, graph, versions and pending", docs_sha256(a.docs) == docs_sha256(b.docs) and a.content() == b.content()  # noqa: E501
              and a.refs() == b.refs() and strip(a) == strip(b)
              and a.svc.state().pending_sections == b.svc.state().pending_sections)  # fmt: skip
    case.done()


def test_st_08_delete_then_send_again(case, make_env):
    for between in (False, True):
        env = make_env()
        fake_depends(env)
        env.depends_round()
        refs, dep, text = env.refs(), depends(env), env.read(INIT)
        env.up({}, deletes=[(INIT, None)])
        case.must("links to it are gone", not [e for e in env.refs() if INIT in e[0] + e[1]])
        if between:
            env.depends_round()
        env.up({INIT: text}, kind=NEW)
        case.must(
            f"round between={between}: every link is back, version 2",
            env.refs() == refs and env.current(INIT)[0].order == 2,
        )
        case.must("waits for DEPENDS", env.svc.state().kb_state == "depends_pending")
        env.depends_round()
        case.must("DEPENDS as at first after the round", depends(env) == dep and env.svc.state().kb_state == "in_sync")
        case.must("invariants", not env.broken_invariants(True), env.broken_invariants())
    case.done()


def test_st_09_pending_sections_add_up(case, make_env):
    env = make_env()
    fake_depends(env)
    env.depends_round()

    def hashes() -> dict[str, str]:
        return {k: n["content_hash"] for k, n in env.nodes().items() if n["node_type"] == "Section"}

    want: set[str] = set()
    stack = []
    texts = [
        {DIS: edit_once(env.read(DIS), "## Dealing with", "## Extra part\n\nZebra.\n\n## Dealing with")},
        {INIT: add_sentence(env.read(INIT), "Yak.")},
        {DIS: add_sentence(env.read(DIS), "Yak.")},  # the section added by job 1 goes again
    ]
    for i, files in enumerate(texts, 1):
        h0 = hashes()
        stack.append(set(want))
        job = env.up(files)
        h1 = hashes()
        want = (want | {k for k in h1 if h0.get(k) != h1[k]}) & set(h1)
        case.must(f"job {i}: pending = independent count", set(env.svc.state().pending_sections) == want,
                  set(env.svc.state().pending_sections) ^ want)  # fmt: skip
        case.must(f"job {i}: no DEPENDS touches a changed section", not [e for e in depends(env) if set(e) & want])
    env.svc.rollback(job.job_id)
    case.must("rollback restores pending", set(env.svc.state().pending_sections) == stack[-1])
    env.runner.codes["g3"] = [2]
    try:
        env.depends_round()
    except StageFailed as e:
        case.must("a failed round keeps pending", set(env.svc.state().pending_sections) == stack[-1])
        env.svc.retry(e.job.job_id)
    case.must(
        "a finished round clears it", env.svc.state().pending_sections == [] and env.svc.state().kb_state == "in_sync"
    )
    case.done()


def test_st_10_changed_and_changed_back(case, make_env):
    env = make_env()
    fake_depends(env)
    env.depends_round()
    dep, text = depends(env), env.read(DIS)
    env.up({DIS: add_sentence(text, "Zebra.")})
    env.up({DIS: text})
    case.must(
        "the state says DEPENDS is not complete", env.svc.state().kb_state == "depends_pending" and depends(env) < dep
    )
    env.depends_round()
    case.must("the same DEPENDS after the round", depends(env) == dep)
    case.done()


# ------------------------------------------------------------------ two people, failures


def test_cr_01_lost_update(case, make_env):
    env = make_env()
    v1 = env.read(LIFE)
    a = add_sentence(v1, "Work of A.")
    b = edit_once(v1, "## Container probes\n", "## Container probes\n\nWork of B.\n")
    env.up({LIFE: a})
    plan = env.plan({LIFE: b})
    case.bug("B is told that the file is based on version 1, not on A's version 2 (H1, Q4)",
             says(plan, "version 1", "version 2", "based on", "older"), plan["warnings"])  # fmt: skip
    job = env.draft({LIFE: b})
    env.svc.plan(job)
    e = refused(lambda: env.svc.commit(job))
    kept = env.search("Work of A.")
    env.up({LIFE: b})
    case.note("after B: A's sentence, B's sentence found in", f"{env.search('Work of A')}, {env.search('Work of B')}")
    case.bug(
        "A's work stays current until B confirms its loss", e is not None and e.status == 409 and kept, f"{e}; {kept}"
    )
    case.done()


def test_cr_02_plan_made_before_another_commit(case, make_env):
    env = make_env()
    for mine, theirs in ((DIS, INIT), (DIS, DIS)):
        b = env.draft({mine: add_sentence(env.read(mine), f"B {theirs}.")})
        env.svc.plan(b)
        env.up({theirs: add_sentence(env.read(theirs), "A.")})
        after_a = docs_sha256(env.docs)
        e = refused(lambda b=b: env.svc.commit(b))
        case.must(
            "B's old plan is refused with 409, nothing changed",
            e and e.status == 409 and docs_sha256(env.docs) == after_a,
            e,
        )
        case.must("B's files are still there to plan again", env.svc.plan(b).status == "planned")
    case.done()


@pytest.fixture
def client_of(tmp_path):
    from fastapi.testclient import TestClient

    from depgraph_viz.app import create_app
    from depgraph_viz.settings import Settings

    def make(env: Env):
        app = create_app(Settings(static_dir=tmp_path / "none"), repository=object(), upload_service=env.svc)  # type: ignore[arg-type]
        return TestClient(app, base_url="http://127.0.0.1:8765"), app

    return make


def test_cr_03_upload_pressed_twice(case, make_env, client_of):
    env = make_env()
    client, app = client_of(env)
    twice = 0
    with client:
        for i in range(50):
            job = env.draft({DIS: add_sentence(env.read(DIS), f"Round {i}.")})
            f = env.svc.job(job).files[0].file_id
            env.svc.update_file(job, f, base_version=env.current(DIS)[0].order)
            env.svc.plan(job)
            env.runner.calls.clear()
            codes: list[int] = []
            ts = [
                threading.Thread(target=lambda: codes.append(client.post(f"/api/uploads/{job}/commit").status_code))  # noqa: B023
                for _ in range(2)
            ]
            [t.start() for t in ts]
            [t.join() for t in ts]
            app.state.upload_worker.wait()
            ok = (
                sorted(codes) == [202, 409]
                and env.runner.calls == ["g0", "g1", "g2", "g5"]
                and env.svc.job(job).status == "succeeded"
            )
            twice += not ok
    case.must("50 double clicks: one 202, one 409, each stage once", twice == 0, f"{twice} wrong")
    case.must("51 versions", env.current(DIS)[0].order == 51, env.current(DIS)[0].order)
    case.done()


def test_cr_04_two_tabs_one_job(case, make_env, client_of):
    env = make_env()
    client, app = client_of(env)
    with client:
        job = env.svc.create().job_id
        f = env.svc.add_file(job, "x.md", b"# X\n\nText.\n").file_id
        for dest in ("tab/one.md", "tab/two.md"):  # tab 1 plans `one`; then tab 2 changes it to `two` and plans
            client.patch(f"/api/uploads/{job}/files/{f}", json={"upload_as": NEW, "dest_path": dest})
            r = client.post(f"/api/uploads/{job}/plan")
            case.must(f"plan {dest}", r.status_code == 200, r.text[:100])
        r = client.post(f"/api/uploads/{job}/commit")  # tab 1 still shows `one`
        app.state.upload_worker.wait()
    case.gap(
        "tab 1 cannot commit a plan it does not show (Q2)",
        r.status_code == 409,
        f"{r.status_code}; wrote {[p for p in docs_sha256(env.docs) if p.startswith('tab')]}",
    )
    case.done()


class Flaky(FakeServer):
    """The fake LLM server; call number k fails as scripted."""

    def __init__(self, judge, faults):
        super().__init__(judge)
        self.faults, self.n = dict(faults), 0

    def post(self, url, json):  # noqa: A002
        self.n += 1
        f = self.faults.get(self.n)
        req = httpx.Request("POST", url)
        if isinstance(f, int):
            return httpx.Response(f, text="scripted", request=req)
        if f:
            raise f("scripted", request=req)
        return super().post(url, json)


def test_cr_05_llm_faults_in_g4(case, g4_inputs, monkeypatch):  # noqa: F811
    cfg, judge = g4_inputs, lambda a, b: "yes" if a[1] != b[1] else "no"
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)

    def install(faults):
        fake = Flaky(judge, faults)
        monkeypatch.setattr(llm.httpx, "Client", lambda timeout, headers: fake)
        return fake

    path = cfg.layout.edges_depends_cross
    key = lambda: {(e["source"], e["target"]) for e in read_jsonl(path)}  # noqa: E731
    ref = install({})
    run_g4(cfg)
    want, calls = key(), ref.n
    case.must("a clean run gives edges", want, want)
    for what, fault, dies in (("429", 429, 0), ("500", 500, 0), ("connection reset", httpx.ConnectError, 0),
                              ("read timeout", httpx.ReadTimeout, 1), ("400", 400, 1)):  # fmt: skip
        for k in (1, calls):
            shutil.rmtree(cfg.paths.cache)
            before = path.read_bytes()
            fake = install({k: fault})
            try:
                run_g4(cfg)
                failed = False
            except LLMError:
                failed = True
            case.must(f"{what} at call {k}: {'stops' if dies else 'retried'}", failed == bool(dies))
            if failed:
                case.must(f"{what} at call {k}: the old edge file is intact", path.read_bytes() == before)
                again = install({})
                run_g4(cfg)
                case.must(
                    f"{what} at call {k}: the rerun asks only what is missing",
                    again.n == calls - (k - 1),
                    (again.n, calls, k),
                )
            else:
                case.must(f"{what}: one extra call", fake.n == calls + 1, (fake.n, calls))
            case.must(f"{what} at call {k}: same edges as a clean run", key() == want)
    case.done()


def three(env: Env) -> tuple[Any, ...]:
    return ({PODS + "new.md": "# New\n\nText.\n", DIS: add_sentence(env.read(DIS), "Zebra.")}, [(EPH, PODS + "new.md")])


def test_cr_06_crash_at_every_boundary(case, make_env, monkeypatch):
    normal = make_env()
    normal.up(*three(normal))
    copies = {"n": 0}
    count = make_env()
    real = store._copy_atomic
    monkeypatch.setattr(store, "_copy_atomic", lambda *a: (copies.__setitem__("n", copies["n"] + 1), real(*a))[1])
    count.up(*three(count))
    monkeypatch.undo()
    saves = {"n": 0}
    monkeypatch.setattr(
        service_mod, "save_job", lambda *a, _r=service_mod.save_job: (saves.__setitem__("n", saves["n"] + 1), _r(*a))[1]
    )
    count2 = make_env()
    j = count2.draft(*three(count2))
    count2.svc.plan(j)
    count2.svc.commit(j, "qa")
    saves["n"] = 0
    count2.svc.run(j)
    monkeypatch.undo()
    points = [("copy", i) for i in range(1, copies["n"] + 1)] + [("save", i) for i in range(1, saves["n"] + 1)]
    points += [(s, 1) for s in ("g0", "g1", "g2", "g5")]
    stuck, bad_roll, bad_retry = [], [], []
    for what, i in points:
        for then in ("retry", "rollback"):
            env = make_env()
            before = kb_picture(env.svc)
            job = env.draft(*three(env))
            env.svc.plan(job)
            env.svc.commit(job, "qa")
            boom = KeyboardInterrupt()
            if what == "copy":
                monkeypatch.setattr(store, "_copy_atomic", boom_after(store._copy_atomic, boom, i))
            elif what == "save":
                monkeypatch.setattr(service_mod, "save_job", boom_after(service_mod.save_job, boom, i))
            else:
                env.runner.before[what] = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
            try:  # noqa: SIM105
                env.svc.run(job)
            except KeyboardInterrupt:
                pass
            monkeypatch.undo()
            from qa.harness import Runner  # a fresh process: new runner, the lock's owner is dead

            process_died(env.svc)
            env.runner = Runner(env.cfg)
            from conftest import fake_tokenizer, isolate

            isolate(monkeypatch)
            fake_tokenizer(monkeypatch)
            env.svc = make_service(env.cfg, env.runner)
            st = env.svc.job(job).status
            try:
                if st == "succeeded":  # the crash came after the end: both ways must still work
                    if then == "rollback":
                        env.svc.rollback(job)
                elif st == "queued":
                    env.svc.run(job) if then == "retry" else env.svc.cancel(job)
                else:
                    env.svc.retry(job) if then == "retry" else env.svc.rollback(job)
            except Exception as e:  # noqa: BLE001 - every dead end is a result
                stuck.append((what, i, then, st, str(e)[:120]))
                continue
            if then == "rollback":
                pic = kb_picture(env.svc)
                if pic != before:
                    bad_roll.append((what, i, [k for k in pic if pic[k] != before[k]]))
            elif env.content() != normal.content() or env.refs() != normal.refs() or env.broken_invariants():
                bad_retry.append((what, i, env.broken_invariants()))
            shutil.rmtree(env.base)
    case.note("crash points x 2 ways out", f"{len(points)} x 2")
    case.must("no dead end", not stuck, stuck)
    case.must("rollback = before, byte for byte", not bad_roll, bad_roll)
    case.must("retry = a normal run", not bad_retry, bad_retry)
    case.done()


def test_cr_07_retry_three_times(case, make_env):
    for stage in ("g1", "g2", "g5"):
        env = make_env()
        job = env.draft({DIS: add_sentence(env.read(DIS), "Zebra.")})
        env.svc.plan(job)
        env.svc.commit(job, "qa")
        env.runner.codes[stage] = [2, 2, 2]
        snap = []
        for i in range(4):
            try:
                env.svc.run(job) if i == 0 else env.svc.retry(job)
            except StageFailed:
                s = env.svc.kb.job(job).snapshot
                snap.append(sorted((p.name, sha(p.read_bytes())) for p in s.rglob("*") if p.is_file()))
        case.must(f"{stage}: one new version, same snapshot, finished", env.current(DIS)[0].order == 2 and len(snap) == 3  # noqa: E501
                  and snap[0] == snap[1] == snap[2] and env.svc.job(job).status == "succeeded")  # fmt: skip
        case.must(f"{stage}: invariants", not env.broken_invariants(True), env.broken_invariants())
    case.done()


def test_cr_08_stage_says_ok_but_is_wrong(case, make_env):
    """The stage exits 0 and its files are wrong: the job must not succeed, and Neo4j must keep the old graph."""

    def edit(name, fn):
        def run(env):
            path = env.cfg.layout.root / name
            path.write_text("".join(fn(path.read_text().splitlines(keepends=True))))

        return run

    half = lambda rows: rows[: len(rows) // 2]  # noqa: E731
    faults = {
        "g1 writes nothing": ("skip", "g1", None),
        "g1 writes half of nodes.jsonl": ("after", "g1", edit("nodes.jsonl", half)),
        "g1 writes no REFERENCES": (
            "after", "g1", edit("edges_structural.jsonl", lambda rows: [x for x in rows if '"REFERENCES"' not in x])),
        "g1 changes one word": (
            "after", "g1", edit("nodes.jsonl", lambda rows: [x.replace("Zebra", "Horse") for x in rows])),
        "g1 writes half of passages.jsonl": ("after", "g1", edit("passages.jsonl", half)),
        "g1 writes half of versions.jsonl": ("after", "g1", edit("versions.jsonl", half)),
        "g0 leaves the old corpus": ("skip", "g0", None),
        "g0 writes half of units.jsonl": ("after", "g0", edit("corpus/units.jsonl", half)),
    }  # fmt: skip
    for what, (how, stage, fn) in faults.items():
        env = make_env()
        real, broken, calls = env.runner, [True], []

        def run(s, args, log, prog, how=how, stage=stage, fn=fn, env=env, real=real, broken=broken, calls=calls):
            calls.append(s)
            if broken[0] and how == "skip" and s == stage:
                return type(real("noop", [], log, prog))(exit_code=0, seconds=0.0, summary={})
            r = real(s, args, log, prog)
            if broken[0] and how == "after" and s == stage:
                fn(env)
            return r

        env.svc = make_service(env.cfg, run)  # type: ignore[arg-type]
        try:
            job = env.up({DIS: add_sentence(env.read(DIS), "Zebra.")})
            seen, caught = f"job {job.status}, kb_state {env.svc.state().kb_state}", False
        except StageFailed as e:
            job, seen, caught = e.job, e.job.error, True
        case.bug(f"{what}: caught before the job succeeds (Q12)", caught, seen)
        case.bug(f"{what}: caught before Neo4j changes", "g5" not in calls, calls)
        if caught and stage == "g1":
            broken[0] = False
            job = env.svc.retry(job.job_id)
            case.must(f"{what}: a retry without the fault succeeds", job.status == "succeeded", job.error)
            case.must(f"{what}: and the new text is there", bool(env.search("Zebra.")))
    case.done()

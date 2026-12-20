"""RT-01..10, RF-09 and CR-08 against the real Neo4j, read back through the viewer's own API (QA_LIVE=1).

Every graph is loaded by the real G5 under a run id `qa-...` made here and removed at the end; other runs are never
written. DEPENDS edges are made by hand where a case only needs them to exist."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import threading
import time
import unicodedata
import uuid
from collections import Counter

import pytest

from conftest import REPO, isolate
from depgraph.clients.neo4j_store import delete_run, load_credentials, open_driver
from depgraph.core.config import LLM_KEY_VAR, llm_api_key, load_config
from depgraph.graph.schemas import edge_id
from depgraph.pipeline import g5_neo4j
from depgraph.upload.service import StageFailed
from depgraph.viewer.app import create_app
from depgraph.viewer.db import Database
from depgraph.viewer.repository import GraphRepository
from depgraph.viewer.settings import Settings
from regression.decisions.common import PODS, Case, Env, event, fresh_env, h2_blocks, read_jsonl
from regression.harness import Runner

fastapi = pytest.importorskip("fastapi.testclient")
pytestmark = pytest.mark.skipif(os.environ.get("QA_LIVE") != "1", reason="uses the real Neo4j: set QA_LIVE=1")
LIFE, DISR, EPH, INIT = (
    PODS + x for x in ("pod-lifecycle.md", "disruptions.md", "ephemeral-containers.md", "init-containers.md")
)
real_credentials = load_credentials


class LiveRunner(Runner):
    """As Runner, with the real g5. The credentials are read from the repository's .env in this process only."""

    def __call__(self, stage, args, log_path, on_progress):
        if stage != "g5" or self.codes.get(stage):
            return super().__call__(stage, args, log_path, on_progress)
        self.calls.append(stage)
        if stage in self.before:
            self.before[stage]()
        from depgraph.core.errors import DepgraphError
        from depgraph.upload.runner import StageRun

        t = time.time()
        try:
            g5_neo4j.run_g5(self.cfg)
        except DepgraphError as e:
            return StageRun(exit_code=3, seconds=time.time() - t, stderr_tail=str(e)[-500:])
        return StageRun(exit_code=0, seconds=time.time() - t, summary={"stage": "g5"})


class Live:
    def __init__(self, env: Env, driver) -> None:
        self.env, self.run, self.driver = env, env.cfg.run_id, driver
        assert self.run.startswith("qa-")
        env.runner = LiveRunner(env.cfg)
        env.open()
        self.load()
        app = create_app(Settings(static_dir=env.base / "none"), GraphRepository(Database(driver), Settings()), env.svc)
        self.http = fastapi.TestClient(app, base_url="http://127.0.0.1")

    def load(self) -> None:
        r = self.env.runner("g5", [], self.env.base / "x.log", None)
        assert r.exit_code == 0, r.stderr_tail

    def get(self, route: str, **p):
        return self.http.get(f"/api/{route}", params={"run_id": self.run, **p})

    def found(self, q: str, limit: int = 100) -> set[str]:
        """Documents the search returns."""
        return {self.env.rel(h["node"]["doc_id"]) for h in self.get("search", q=q, limit=limit).json()}

    def cypher(self, query: str) -> list[dict]:
        return Database(self.driver).read(query, run_id=self.run)


@pytest.fixture(scope="module")
def driver():
    creds = load_credentials(REPO / ".env")
    assert not isinstance(creds, list), "Neo4j settings missing"
    with open_driver(*creds) as drv:
        yield drv


@pytest.fixture(scope="module")
def module_patch():
    with pytest.MonkeyPatch.context() as mp:
        isolate(mp)
        mp.setattr(g5_neo4j, "load_credentials", lambda _: real_credentials(REPO / ".env"))
        yield mp


@pytest.fixture(scope="module")
def make_live(driver, module_patch, tmp_path_factory):
    made: list[str] = []

    def make(corpus="K6", edit=None) -> Live:
        run = f"qa-{corpus.lower()}-{uuid.uuid4().hex[:6]}"
        made.append(run)
        return Live(fresh_env(tmp_path_factory.mktemp(run), corpus, edit, {"run_id": run}), driver)

    yield make
    with driver.session() as s:
        for run in made:
            delete_run(s, run)
            assert s.run("MATCH (n:DGNode {run_id: $r}) RETURN count(n) AS n", r=run).single()["n"] == 0


@pytest.fixture(scope="module")
def live_k(make_live) -> Live:
    """The whole Kubernetes corpus; each test puts back what it changed."""
    return make_live("K")


def write_jsonl(path, rows) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def depends(env: Env, pairs: list[tuple[str, str]]) -> list[dict]:
    sid = lambda x: env.svc.id_prefix + x  # noqa: E731
    return [
        {"edge_id": edge_id("DEPENDS", sid(a), sid(b)), "edge_type": "DEPENDS", "run_id": env.cfg.run_id,
         "source": sid(a), "target": sid(b), "cross_document": a.split("#")[0] != b.split("#")[0], "directed": True,
         "method": "qa", "attrs": {"evidence_source": "quote a", "evidence_target": "quote b"}}
        for a, b in pairs
    ]  # fmt: skip


def test_rt_01_old_and_new_value(case, live_k):
    env = live_k.env
    dest, text, exp = event("syn-f414a5a73fc1c6b9-superseding")
    was = env.read(dest)

    def only_in(a: str, b: str) -> str:
        """The longest piece of plain words that one version has and the other has not."""
        bits = (x.strip() for line in a.split("\n") for x in re.split(r"[`\[\]()*<>|]", line))
        return max((x for x in bits if x not in b), key=len)[:200]

    old, new = only_in(was, text), only_in(text, was)
    case.must(
        "before: only the old sentence",
        (dest in live_k.found(old), dest in live_k.found(new)) == (True, False),
        (old, new),
    )
    job = env.up({dest: text})
    case.must("the job succeeded through the real G5", job.status == "succeeded", job.error)
    case.must("after: only the new sentence", (dest in live_k.found(old), dest in live_k.found(new)) == (False, True))
    env.svc.rollback(job.job_id)
    case.must(
        "after rollback: only the old sentence", (dest in live_k.found(old), dest in live_k.found(new)) == (True, False)
    )
    case.done()


def test_rt_02_deleted_page(case, make_live):
    live = make_live()
    env = live.env
    sec = next(k for k in env.nodes() if env.rel(k).startswith(EPH) and "#" in k)
    job = env.up({}, deletes=[(EPH, None)])
    case.must("job succeeded", job.status == "succeeded", job.error)
    left = live.cypher(
        f"MATCH (n:DGNode {{run_id: $run_id}}) WHERE n.doc_id ENDS WITH '{EPH}' RETURN n.node_type AS t, count(*) AS n"
    )
    case.must("no node of any label is left", not left, left)
    codes = {r: live.get(r, node_id=sec).status_code for r in ("node", "neighbours", "dependents")}
    case.must("node, neighbours, dependents answer 404", set(codes.values()) == {404}, codes)
    case.must("search does not return the page", EPH not in live.found("ephemeral"), live.found("ephemeral"))
    for label in ("Document", "Section", "Passage", "Version"):
        g = live.get("graph", labels=label, limit=2000).json()["nodes"]
        case.must(f"graph of {label}s has none", not [n for n in g if EPH in n["id"]])
    case.gap(
        "the 404 names the replacement page (Q14)",
        "replaced" in live.get("node", node_id=sec).text,
        live.get("node", node_id=sec).text[:120],
    )
    case.done()


def test_rt_03_dependents_while_pending(case, make_live):
    live = make_live()
    env = live.env
    want = [
        (DISR + "#voluntary-and-involuntary-disruptions", LIFE + "#pod-lifetime"),
        (INIT + "#_intro", EPH + "#_intro"),
    ]
    ids = env.nodes()
    want = [(a, b) for a, b in want if env.svc.id_prefix + a in ids and env.svc.id_prefix + b in ids]
    assert len(want) == 2, "section ids changed"
    write = lambda: write_jsonl(env.cfg.layout.edges_depends_cross, depends(env, want))  # noqa: E731
    write()
    live.load()
    asked, other = (env.svc.id_prefix + b for _, b in want)
    ask = lambda n: live.get("dependents", node_id=n)  # noqa: E731
    case.must("before: one dependent each", len(ask(asked).json()["direct"]) == len(ask(other).json()["direct"]) == 1)
    head, blocks = h2_blocks(env.read(LIFE))
    i = next(i for i, b in enumerate(blocks) if b.startswith("## Pod lifetime"))
    blocks[i] = blocks[i].rstrip("\n") + "\n\nZebra.\n\n"
    env.up({LIFE: head + "".join(blocks)})
    r, state = ask(asked), live.http.get("/api/capabilities").json()
    pending = env.svc.state().pending_sections
    case.must(
        "the state is depends_pending and lists the section",
        state["kb_state"] == "depends_pending" and asked in pending,
        state,
    )
    case.note("answer while pending", f"HTTP {r.status_code}, direct {r.json()['direct']}, fields {sorted(r.json())}")
    case.bug("an empty answer is told apart from 'nobody depends on it' (H8)", r.json().get("complete") is False and r.json()["reason"],  # noqa: E501
             r.json().get("reason"))  # fmt: skip
    case.must("a section that is not pending keeps its answer", len(ask(other).json()["direct"]) == 1)
    env.runner.before["g4"] = write
    env.depends_round()
    case.must(
        "after the round the dependent is back",
        len(ask(asked).json()["direct"]) == 1 and env.svc.state().kb_state == "in_sync",
    )
    case.bug(
        "after the round the answer says it is complete", ask(asked).json().get("complete") is True, ask(asked).json()
    )
    case.done()


def test_rt_04_old_value_on_another_page(case, live_k):
    env = live_k.env
    dest, text, exp = event("syn-001a037bcc5d6f50-superseding")
    old, new = exp["fact"]["old_value"], exp["fact"]["new_value"]
    flag = {p.removeprefix("kubernetes/docs/") for p in exp["must_flag_documents"]} - {dest}
    job = env.up({dest: text})
    hits = live_k.get("search", q=old, limit=100).json()
    still = {env.rel(h["node"]["doc_id"]) for h in hits}
    case.must("new value found on the updated page", dest in live_k.found(new), new)
    case.must("the search returns every page that keeps the old value", flag <= still, (sorted(flag), sorted(still)))
    case.gap(
        "those hits carry a sign that a newer value exists (Q12)",
        any("stale" in h or "warning" in h for h in hits),
        f"{old} -> {new}; hit fields {sorted(hits[0])}; pages {sorted(still)}",
    )
    env.svc.rollback(job.job_id)
    case.done()


def test_rt_05_two_pages_that_disagree(case, live_k):
    env = live_k.env
    dest, text, exp = event("syn-001a037bcc5d6f50-conflicting")
    job = env.up({dest: text})
    pages = {p.removeprefix("kubernetes/docs/") for p in exp["must_flag_documents"]} | {dest}
    word = exp["fact"].get("subject") or exp["fact"]["old_value"]
    case.note("searched", f"{word!r}; fact { ({k: str(v)[:60] for k, v in exp['fact'].items()}) }")
    for q in (exp["fact"]["old_value"], exp["fact"]["new_value"]):
        case.note(f"pages for {q!r} at the default limit", sorted(live_k.found(q, 20)))
    both = live_k.found(exp["fact"]["old_value"], 20) | live_k.found(exp["fact"]["new_value"], 20)
    case.must("both sides can be found", pages <= both, (sorted(pages), sorted(both)))
    case.gap(
        "one answer shows both sides as disagreeing (Q12)",
        False,
        "each value has to be searched for on its own; hits carry no date or version",
    )
    env.svc.rollback(job.job_id)
    case.done()


def test_rt_06_bookmarked_ids(case, make_live):
    live = make_live(edit=lambda docs: (docs / DISR).write_text(
        (docs / DISR).read_text(encoding="utf-8") + "\n## Twice\n\nFirst text.\n\n## Twice\n\nSecond text.\n", encoding="utf-8"))  # fmt: skip  # noqa: E501
    env, pre = live.env, live.env.svc.id_prefix
    text = env.read(DISR)
    twice = sorted(k for k in env.nodes() if "twice" in k and env.rel(k).startswith(DISR))
    case.must("two sections with one heading have two ids", len(twice) == 2, twice)
    old = {k: live.get("node", node_id=k).json()["properties"] for k in twice}
    env.up(
        {
            DISR: text.replace("\n## Twice\n\nFirst", "\n## Twice\n\nZero text.\n\n## Twice\n\nFirst").replace(
                "## Pod disruption budgets", "## PDB"
            )
        }
    )
    gone = pre + DISR + "#pod-disruption-budgets"
    case.must("renamed heading: 404", live.get("node", node_id=gone).status_code == 404)
    now = {k: live.get("node", node_id=k).json()["properties"] for k in twice}
    moved = [k for k in twice if now[k]["text"] != old[k]["text"]]
    case.note(
        "ids that now hold another section's text",
        [(env.rel(k), old[k]["text"][-12:], now[k]["text"][-12:]) for k in moved],
    )
    case.must(
        "the hash shows that the text under the id is another one",
        all(now[k]["content_hash"] != old[k]["content_hash"] for k in moved),
        [sorted(now[k]) for k in twice][:1],
    )
    case.gap(
        "an old id never opens another section without a sign (known limit of `~2`)", not moved, f"{len(moved)} ids"
    )
    env.up({PODS + "moved.md": env.read(DISR)}, deletes=[(DISR, PODS + "moved.md")])
    case.must("renamed page: 404", live.get("node", node_id=twice[0]).status_code == 404)
    case.done()


ODD = "---\ntitle: ทดสอบ\n---\n\nสวัสดี \U0001f680 น้ำ ๑๒๓ a b\n\n## ตาราง\n\n| ก | ข |\n|---|---|\n| 1 | `x\\|y` |\n\n## Code\n\n```yaml\nkey: \"a\\tb\"\n  nested: 'ไทย'\n```\n"  # noqa: E501


def test_rt_07_same_text_in_every_layer(case, make_live):
    live = make_live(edit=lambda docs: (docs / "odd.md").write_text(ODD, encoding="utf-8"))
    files = {k: n["text"] for k, n in live.env.nodes().items() if n["node_type"] in ("Document", "Section")}
    db = {
        r["id"]: r["t"]
        for r in live.cypher(
            "MATCH (n:DGNode {run_id: $run_id}) WHERE n.node_type IN ['Document', 'Section'] RETURN n.node_id AS id, n.text AS t"  # noqa: E501
        )
    }
    case.must(
        "nodes.jsonl = Neo4j, every text",
        files == db,
        f"{len(files)} nodes; differ {[k for k in files if files[k] != db.get(k)][:3]}",
    )
    bad = [k for k, t in files.items() if live.get("node", node_id=k).json()["properties"].get("text") != t]
    case.must("Neo4j = /api/node, every text", not bad, bad[:3])
    odd = "\n".join(t for k, t in files.items() if "odd.md#" in k and t)
    case.must(
        "Thai, emoji, table, code and no-break space survive",
        all(x in odd for x in ("\U0001f680", "น้ำ ๑๒๓", "| 1 | `x\\|y` |", 'key: "a\\tb"', "'ไทย'")),
        odd[:200],
    )
    case.note("no-break space kept as written", "a b" in odd)
    case.done()


def test_rt_08_search_during_the_reload(case, live_k):
    """Polls from a second connection while G5 removes and loads the run again, then while G5 dies half way."""
    env = live_k.env
    full, types = len(live_k.found("kubelet")), live_k.get("schema").json()["types"]
    total = len(env.nodes())
    seen: list[tuple[float, int, int]] = []
    stop = threading.Event()

    def poll():
        t0 = time.time()
        while not stop.is_set():
            r = live_k.get("search", q="kubelet", limit=100)
            seen.append(
                (
                    time.time() - t0,
                    r.status_code,
                    len({h["node"]["doc_id"] for h in r.json()}) if r.status_code == 200 else -1,
                )
            )
            time.sleep(0.05)

    th = threading.Thread(target=poll)
    th.start()
    t = time.time()
    live_k.load()
    took = time.time() - t
    stop.set()
    th.join()
    short = [x for x in seen if x[1] == 200 and x[2] < full]
    window = short[-1][0] - short[0][0] if short else 0
    case.note(
        "reload",
        f"{total} nodes, {took:.1f} s; {len(seen)} polls, {len(short)} short answers, {sum(x[2] == 0 for x in short)} empty, over {window:.1f} s; status {Counter(x[1] for x in seen)}",  # noqa: E501
    )
    case.gap(
        "an answer during the reload is never a normal, incomplete one (Q11)",
        not short,
        f"{len(short)}/{len(seen)} answers were incomplete with HTTP 200",
    )
    real = g5_neo4j.load_edges
    calls = iter(range(99))

    def die(*a):
        if next(calls) == 1:
            raise g5_neo4j.SetupError("STOP: qa fault")
        return real(*a)

    g5_neo4j.load_edges = die
    try:
        r = env.runner("g5", [], env.base / "x.log", None)
    finally:
        g5_neo4j.load_edges = real
    s = live_k.get("schema").json()
    case.note(
        "after G5 died half way",
        f"exit {r.exit_code}; edge types left {s['types']}; search still 200 with {len(live_k.found('kubelet'))}/{full} pages",  # noqa: E501
    )
    live_k.load()
    case.must(
        "running G5 again repairs the graph",
        len(live_k.found("kubelet")) == full and live_k.get("schema").json()["types"] == types,
        types,
    )
    case.done()


def test_rt_09_more_hits_than_the_limit(case, live_k):
    env = live_k.env
    n = sum(
        1
        for k, v in env.nodes().items()
        if "pod" in (v.get("text") or "").lower()
        or "pod" in k.lower()
        or any("pod" in h.lower() for h in v["heading_path"])
    )
    r = {k: live_k.get("search", q="pod", limit=k) for k in (1, 20, 100, 101)}
    case.must("101 is refused", r[101].status_code == 422, r[101].status_code)
    ids = {k: [h["node"]["id"] for h in r[k].json()] for k in (1, 20, 100)}
    case.must(
        "the limit is kept and the order is the same",
        [len(ids[k]) for k in (1, 20, 100)] == [1, 20, 100] and ids[100][:20] == ids[20] and ids[20][:1] == ids[1],
    )
    again = [[h["node"]["id"] for h in live_k.get("search", q="pod", limit=100).json()] for _ in range(5)]
    case.must("same answer 5 times", all(a == ids[100] for a in again))
    case.gap(
        "the answer says that it was cut (Q12)",
        isinstance(r[20].json(), dict) or "x-total-count" in r[20].headers,
        f"a bare list of 20; {n} nodes match",
    )
    case.done()


def test_rt_10_thai_forms(case, make_live):
    words = {"sara am": "น้ำมัน", "sara am decomposed": "น้ํามัน", "tone before nikhahit": "นํ้ามัน", "thai digits": "ปี ๒๕๖๙", "arabic digits": "ปี 2569", "nbsp": "ค่า ไฟ", "space": "ค่า ไฟ",  # noqa: E501
             "latin NFC": unicodedata.normalize("NFC", "résumé"), "latin NFD": unicodedata.normalize("NFD", "résumé")}  # fmt: skip  # noqa: E501

    def pages(docs):
        for i, w in enumerate(words.values()):
            (docs / f"w{i}.md").write_text(f"# Page {i}\n\nคำว่า {w} ที่นี่\n", encoding="utf-8")

    live = make_live(edit=pages)
    names = list(words)
    grid = {q: [names[int(p[1:-3])] for p in sorted(live.found(words[q])) if p.startswith("w")] for q in names}
    case.must("every form but NFD finds itself", all(q in grid[q] for q in names if q != "latin NFD"), grid)
    case.gap(
        "text copied from a file in NFD finds its own page (Q16)",
        "latin NFD" in grid["latin NFD"],
        "G1 stores NFC, the query is not normalised: no hit",
    )
    same = (
        ("sara am", "sara am decomposed"),
        ("latin NFC", "latin NFD"),
        ("thai digits", "arabic digits"),
        ("nbsp", "space"),
        ("sara am", "tone before nikhahit"),
    )
    miss = [f"{a} / {b}" for a, b in same if b not in grid[a] or a not in grid[b]]
    case.gap("forms that look the same find each other (Q16)", not miss, f"{len(miss)}/5 pairs do not: {miss}")
    case.done()


def test_rf_09_two_hop_has_no_self(case, make_live):
    live = make_live()
    env = live.env
    a, b = DISR + "#_intro", LIFE + "#_intro"
    write_jsonl(env.cfg.layout.edges_depends_cross, depends(env, [(a, b), (b, a)]))
    live.load()
    r = live.get("dependents", node_id=env.svc.id_prefix + a).json()
    case.must(
        "a depends on b and b on a: direct is b, two_hop has no a",
        r["direct"] == [env.svc.id_prefix + b] and not r["two_hop"],
        (r["direct"], r["two_hop"]),
    )
    case.done()


def test_cr_08_wrong_result_with_the_real_load(case, make_live):
    """The scripted CR-08 skipped G5; here its count checks get their chance."""
    for fault in ("half of nodes.jsonl", "no REFERENCES", "text of one node changed"):
        live = make_live()
        env = live.env
        lay, real = env.cfg.layout, env.runner.__class__.__call__

        def broken(self, stage, args, log, on, fault=fault, lay=lay, real=real):
            r = real(self, stage, args, log, on)
            if stage == "g1":
                nodes = read_jsonl(lay.nodes)
                if fault.startswith("half"):
                    write_jsonl(lay.nodes, nodes[: len(nodes) // 2])
                elif fault.startswith("no"):
                    write_jsonl(
                        lay.edges_structural,
                        [e for e in read_jsonl(lay.edges_structural) if e["edge_type"] != "REFERENCES"],
                    )
                else:
                    nodes[-1]["text"] = "wrong"
                    write_jsonl(lay.nodes, nodes)
            return r

        env.runner.__class__ = type("Broken", (LiveRunner,), {"__call__": broken})
        try:
            job = env.up({EPH: env.read(EPH) + "\nZebra.\n"})
        except StageFailed as e:
            job = e.job
        case.bug(
            f"{fault}: caught before the job succeeds (Q12)",
            job.status != "succeeded",
            f"{job.status}; {str(job.error)[:160]}",
        )
    case.done()


# ------------------------------------------------------------------ the real models (G2 embeddings, G3 / G4 judge)


class ModelRunner(LiveRunner):
    """Every stage for real; the embedding model and the LLM are those of config/data.yaml + .env."""

    def __call__(self, stage, args, log_path, on_progress):
        if stage not in ("g2", "g3", "g4"):
            return super().__call__(stage, args, log_path, on_progress)
        from depgraph.pipeline.cli import main
        from depgraph.upload.runner import StageRun

        self.calls.append(stage)
        t, err = time.time(), io.StringIO()
        key = llm_api_key(REPO / "config" / "data.yaml")  # for this call only; never written to the copy
        with (
            pytest.MonkeyPatch.context() as mp,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            if key:
                mp.setenv(LLM_KEY_VAR, key)
            code = main(["--config", str(self.cfg.config_file), stage, *args])
        return StageRun(exit_code=code, seconds=time.time() - t, stderr_tail=err.getvalue()[-800:])


@pytest.fixture(scope="module")
def make_real(driver, module_patch, tmp_path_factory):
    """make_real(edit) -> Env on K6 with real g0..g5; g2 has run once."""
    real = load_config(REPO / "config" / "data.yaml")
    over = {
        "llm": real.llm.model_dump(mode="json"),
        "embedding": real.embedding.model_dump(mode="json"),
        "related": real.related.model_dump(mode="json"),
        "depends": {**real.depends.model_dump(mode="json"), "window": 1},  # G3 is not what these cases ask about
    }
    made = []

    def make(edit=None) -> Env:
        run = f"qa-real-{uuid.uuid4().hex[:6]}"
        made.append(run)
        env = fresh_env(tmp_path_factory.mktemp(run), "K6", edit, {**over, "run_id": run})
        env.runner = ModelRunner(env.cfg)
        env.open()
        r = env.runner("g2", [], env.base / "x.log", None)
        assert r.exit_code == 0, r.stderr_tail
        return env

    yield make
    with driver.session() as s:
        for run in made:
            delete_run(s, run)


def top5(env: Env) -> dict[str, list[str]]:
    """Section -> its RELATED neighbours under the loaded rule top_k:5, nearest first."""
    out: dict[str, list[tuple[int, str]]] = {}
    for e in read_jsonl(env.cfg.layout.edges_related):
        # rank_source: the rank of `source` in the list of `target`
        for of, what, rank in (
            (e["target"], e["source"], e["attrs"]["rank_source"]),
            (e["source"], e["target"], e["attrs"]["rank_target"]),
        ):
            if rank is not None and rank <= 5:
                out.setdefault(of, []).append((rank, what))
    return {k: [env.rel(w) for _, w in sorted(v)] for k, v in out.items()}


def test_dk_01_copy_takes_related_places(case, make_real):
    from regression.decisions.test_links_dupes import REWRITE

    env = make_real()
    before = top5(env)
    copy = "concepts/copy/ephemeral-containers.md"
    job = env.up({copy: env.read(EPH)})
    case.must("the job succeeded with real G2 and G5", job.status == "succeeded", job.error)
    after = top5(env)
    lost = {k: [x for x in v if x not in after.get(k, [])] for k, v in before.items()}
    hit = {k: v for k, v in lost.items() if v}
    case.note(
        "RELATED top-5 places taken by the copy",
        f"{sum(map(len, hit.values()))} of {sum(map(len, before.values()))} places, in {len(hit)} of {len(before)} sections",  # noqa: E501
    )
    case.gap(
        "a copy does not push real neighbours out of RELATED (Q2)",
        not hit,
        {env.rel(k): v for k, v in list(hit.items())[:2]},
    )
    env.svc.rollback(job.job_id)
    case.must("rollback gives the old neighbours back", top5(env) == before)

    sub, page = Case("DK-03"), PODS + "outages.md"
    env.up({page: REWRITE})
    rank = {
        env.rel(k): [i for i, x in enumerate(v, 1) if x.startswith(DISR)]
        for k, v in top5(env).items()
        if env.rel(k).startswith(page)
    }
    sub.note("places (1-5) of the original page among the neighbours of each rewritten section", rank)
    sub.gap(
        "RELATED sees the original from every rewritten section (Q10)",
        rank and all(rank.values()),
        f"{sum(map(bool, rank.values()))}/{len(rank)} sections",
    )
    sub.gap(
        "that signal reaches the uploader (Q10)",
        False,
        "RELATED exists only after the commit; the plan and the job say nothing",
    )
    sub.rows_out()
    case.done()


DEFINITION = """---
title: Kubelet
---

## What the kubelet is

The kubelet is the agent that runs on each node. It starts the containers that a PodSpec describes, watches them
and restarts them when they fail.

## Static Pod

A static Pod is a Pod that the kubelet manages directly, without the API server observing it.
"""
USES = """---
title: Debug a static Pod
---

## Change a static Pod

To change a static Pod, edit its manifest and wait until the kubelet has restarted it. Do not use the API server for this.
"""  # noqa: E501


def test_ai_09_definition_arrives_later(case, make_real):
    def few(docs):
        for p in (LIFE, DISR, INIT, PODS + "_index.md"):
            (docs / p).unlink(missing_ok=True)
        (docs / "debug.md").write_text(USES, encoding="utf-8")

    env = make_real(few)

    def deps():
        rows = [
            e for f in (env.cfg.layout.edges_depends_within, env.cfg.layout.edges_depends_cross) for e in read_jsonl(f)
        ]
        return {
            (env.rel(e["source"]), env.rel(e["target"])): (e["attrs"].get("evidence_target"), e["attrs"].get("reason"))
            for e in rows
        }

    def round_():
        try:
            j = env.depends_round()
        except StageFailed as e:
            j = e.job
        return j.status, str(j.error)[:200]

    case.note("pages", sorted(p.name for p in env.docs.rglob("*.md")))
    case.note("round before", round_())
    early = {k: v for k, v in deps().items() if k[0].startswith("debug.md")}
    case.note("DEPENDS of the page before its definition exists (for a person to check)", early)
    case.must("no DEPENDS from the page to a page that does not define its words", not early, early)
    if env.svc.state().kb_state == "stale":  # the checkpoint asks a person when few edges were found
        env.svc.decide(env.svc.jobs()[0].job_id, "load")
    env.up({"kubelet.md": DEFINITION})
    case.must(
        "only the new sections wait for the round",
        all("kubelet.md" in x for x in env.svc.state().pending_sections),
        env.svc.state().pending_sections,
    )
    case.note("round after", round_())
    pairs = {(env.rel(c["source"]), env.rel(c["target"])) for c in read_jsonl(env.cfg.layout.candidates)}
    asked = sorted(p for p in pairs if p[0].startswith("debug.md") and p[1].startswith("kubelet.md"))
    case.must("the definition page is now a candidate of the old page", asked, asked)
    late = {k: v for k, v in deps().items() if k[0].startswith("debug.md")}
    case.note("DEPENDS of the page after the definition", late)
    case.gap("the old page now depends on the definition", any(k[1].startswith("kubelet.md") for k in late), late)
    case.done()

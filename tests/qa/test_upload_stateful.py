"""A1 / I1-I5: random sequences of upload jobs, failures, retries, DEPENDS rounds, decisions and rollbacks; the
knowledge-base invariants are checked after every step."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from conftest import BASE_CONFIG, _merge, isolate
from depgraph.core.config import load_config
from depgraph.shared.versions import load_version_records
from depgraph_upload import jobs
from depgraph_upload.service import StageFailed
from depgraph_upload.store import UploadRejected, docs_sha256
from qa.harness import FIXTURES, Runner, make_service

DOCS = ["guide/setup.md", "README.md", "guide/scale.md", "guide/new/deep.md"]
TEXTS = [
    "# {t}\n\nFirst version of {t}.\n\n## Install\n\nStep one.\n",
    "# {t}\n\nSecond text of {t}, longer.\n\n## Install\n\nStep two.\n\n## Use\n\nUse it.\n",
    "# {t}\n\nA rewrite of {t}.\n\n## Other\n\nNew heading only.\n",
]
STAGES = [None, None, "g1", "g2", "g5"]


class UploadMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        import tempfile

        self.tmp = Path(tempfile.mkdtemp(prefix="qa-sm-"))
        self.mp = pytest.MonkeyPatch()
        isolate(self.mp)
        from conftest import fake_tokenizer

        fake_tokenizer(self.mp)
        root = self.tmp / "ds"
        shutil.copytree(FIXTURES / "mini-commonmark", root)
        raw = _merge(
            BASE_CONFIG,
            {
                "dataset": {"root": str(root), "versions": str(root / "_kb" / "versions.jsonl")},
                "scope": {"include": ["**"]},
                "upload": {"enabled": True, "keep_snapshots": 2},
                "paths": {"output": str(self.tmp / "output"), "cache": str(self.tmp / "cache"),
                          "runs": str(self.tmp / "runs")},
            },
        )  # fmt: skip
        cfg_path = self.tmp / "config" / "test.yaml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        cfg = load_config(cfg_path)
        self.runner = Runner(cfg)
        assert self.runner("g0", ["--no-env"], self.tmp / "x.log", None).exit_code == 0
        assert self.runner("g1", [], self.tmp / "x.log", None).exit_code == 0
        self.svc = make_service(cfg, self.runner)
        self.svc.init()
        self.log: list[str] = []

    def teardown(self) -> None:
        self.mp.undo()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- rules

    @rule(doc=st.sampled_from(DOCS), text=st.sampled_from(TEXTS), fail=st.sampled_from(STAGES),
          code=st.sampled_from([2, 3]))  # fmt: skip
    def upload(self, doc: str, text: str, fail: str | None, code: int) -> None:
        svc = self.svc
        exists = (svc.kb.docs / doc).exists()
        try:
            job = svc.create()
            f = svc.add_file(job.job_id, doc.rsplit("/", 1)[-1], text.format(t=doc).encode())
            kind = "existing_knowledge_update" if exists else "new_knowledge"
            svc.update_file(job.job_id, f.file_id, upload_as=kind, dest_path=doc)  # type: ignore[arg-type]
            svc.plan(job.job_id)
            svc.commit(job.job_id)
        except UploadRejected as e:
            self.log.append(f"upload {doc}: refused {e}")
            return
        if fail:
            self.runner.codes[fail] = [code]
        try:
            svc.run(job.job_id)
            self.log.append(f"upload {doc} ok")
        except StageFailed:
            self.log.append(f"upload {doc} failed at {fail}")
        self.runner.codes.clear()

    @rule(g4=st.sampled_from([0, 0, 4, 2]))
    def depends(self, g4: int) -> None:
        try:
            job = self.svc.create_depends()
        except UploadRejected as e:
            self.log.append(f"depends refused {e}")
            return
        if g4:
            self.runner.codes["g4"] = [g4]
        try:
            self.svc.run(job.job_id)
            self.log.append("depends ok")
        except StageFailed:
            self.log.append(f"depends stopped g4={g4}")
        self.runner.codes.clear()

    @rule(pick=st.integers(0, 5))
    def rollback(self, pick: int) -> None:
        cands = [j for j in self.svc.jobs() if j.status in ("succeeded", "failed", "needs_decision")]
        if not cands:
            return
        job = cands[pick % len(cands)]
        try:
            self.svc.rollback(job.job_id)
            self.log.append(f"rollback {job.job_id} ok")
        except (UploadRejected, StageFailed) as e:
            self.log.append(f"rollback {job.job_id} refused {e}")

    @rule()
    def retry(self) -> None:
        for j in self.svc.jobs():
            if j.status == "failed":
                try:
                    self.svc.retry(j.job_id)
                    self.log.append(f"retry {j.job_id} ok")
                except (UploadRejected, StageFailed) as e:
                    self.log.append(f"retry {j.job_id} {e}")
                return

    @rule(choice=st.sampled_from(["load", "rollback"]))
    def decide(self, choice: str) -> None:
        for j in self.svc.jobs():
            if j.status == "needs_decision":
                try:
                    self.svc.decide(j.job_id, choice)
                    self.log.append(f"decide {choice} ok")
                except (UploadRejected, StageFailed) as e:
                    self.log.append(f"decide {choice} {e}")
                return

    # ---------------------------------------------------------------- invariants

    @invariant()
    def no_lock_and_not_updating_between_calls(self) -> None:
        assert not self.svc.kb.lock.exists(), self.log  # I3: no job runs between calls
        assert self.svc.state().kb_state != "updating", self.log  # I4

    @invariant()
    def stale_iff_a_job_waits(self) -> None:
        state = self.svc.state()
        waiting = [j for j in self.svc.jobs() if j.status in ("failed", "needs_decision")]
        if state.kb_state == "stale":
            assert any(j.job_id == state.last_job for j in waiting), self.log

    @invariant()
    def versions_are_consistent(self) -> None:  # I2
        recs = load_version_records(self.svc.kb.versions)
        by_doc: dict[str, list] = {}
        for r in recs:
            by_doc.setdefault(r.doc_id, []).append(r)
        for doc, rs in by_doc.items():
            assert sum(r.is_current for r in rs) == 1, (doc, self.log)
            assert sorted(r.order for r in rs) == list(range(1, len(rs) + 1)), (doc, self.log)
            for r in rs:
                if not r.is_current:
                    h = self.svc.kb.history.joinpath(*(r.history_path or "?").split("/"))
                    assert h.exists(), (doc, r.order, self.log)
                    assert hashlib.sha256(h.read_bytes()).hexdigest() == r.content_hash, (doc, r.order, self.log)

    @invariant()
    def docs_match_versions_and_corpus_when_settled(self) -> None:  # I1
        state = self.svc.state()
        if state.kb_state not in ("in_sync", "depends_pending"):
            return
        docs = docs_sha256(self.svc.kb.docs)
        cur = {r.doc_id: r.content_hash for r in load_version_records(self.svc.kb.versions) if r.is_current}
        assert docs == cur, self.log
        manifest = json.loads((self.svc.cfg.corpus_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["inputs"] == docs, self.log

    @invariant()
    def a_waiting_job_has_a_way_out(self) -> None:  # I5
        if self.svc.state().kb_state != "stale":
            return
        last = self.svc.state().last_job
        assert last is not None
        ok = False
        for check in (self.svc.check_retry, self.svc.check_rollback, lambda i: self.svc.check_decide(i, "load")):
            try:
                check(last)
                ok = True
            except UploadRejected:
                pass
        assert ok, self.log


UploadMachine.TestCase.settings = settings(
    max_examples=25, stateful_step_count=10, deadline=None, derandomize=True,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)  # fmt: skip
test_upload_state_machine = pytest.mark.slow(UploadMachine.TestCase)
_ = jobs

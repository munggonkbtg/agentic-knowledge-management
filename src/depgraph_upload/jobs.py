"""Jobs, their state machine, the write lock and the knowledge base state (docs/upload_plan.md 4.5).

A job is `data/_kb/jobs/<job_id>/job.json`, rewritten atomically after every change. Only the job that holds
`data/_kb/LOCK` may change `docs/`, the versions file or `output/<run_id>/`. `state.json` says whether the graph
matches `docs/` (`kb_state`) and which sections still wait for the DEPENDS round.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from depgraph.shared.files import now_utc
from depgraph.shared.schemas import UploadAs
from depgraph_upload.match import Match
from depgraph_upload.store import ContentCheck, KBPaths, UploadRejected, stage_bytes

JobKind = Literal["upload", "depends", "purge"]
JobStatus = Literal[
    "draft", "planned", "queued", "running", "needs_decision", "failed", "succeeded", "cancelled", "rolled_back"
]
KBStateName = Literal["in_sync", "updating", "depends_pending", "stale"]

TRANSITIONS: dict[str, set[str]] = {
    "draft": {"planned", "cancelled"},
    "planned": {"queued", "draft", "cancelled"},
    "queued": {"running", "failed", "cancelled"},  # failed: it could not start (lock held, knowledge base busy)
    "running": {"succeeded", "failed", "needs_decision"},  # cancel() refuses a running job (roll it back instead)
    "needs_decision": {"running", "failed", "rolled_back"},  # failed: a rollback that stopped half-way
    "failed": {"running", "rolled_back"},
    "succeeded": {"failed", "rolled_back"},  # failed: a rollback that stopped half-way
    "cancelled": set(),
    "rolled_back": set(),
}
FINISHED = {"succeeded", "cancelled", "rolled_back"}
JOB_ID = re.compile(r"^\d{8}T\d{6}Z-\d{4,}$")  # 4 digits or more: job 10000 is a job (QA-007)
JOB_SEQ = "job_seq"  # _kb/job_seq: the last sequence number given out (decision 109)


class SensitiveOverride(BaseModel):
    """A person's decision that the kinds the scan flagged in a file are false alarms (decision 97)."""

    model_config = ConfigDict(extra="forbid")

    kinds: list[str]
    reason: str
    at: str


class Confirmation(BaseModel):
    """A person's go-ahead for the plan's reviews, given with the commit (decision 120)."""

    model_config = ConfigDict(extra="forbid")

    reviews: list[str]  # review.Review.key
    reason: str
    at: str


class DeleteEntry(BaseModel):
    """A document this upload job removes from docs/ (decision 117)."""

    model_config = ConfigDict(extra="forbid")

    dest_path: str  # under docs/, normalised
    reason: str
    replaced_by: str | None = None  # a path under docs/ that is current once the job is committed


class JobFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str
    filename: str  # as sent, normalised (store.normalize_filename)
    size: int
    sha256: str
    sensitive: dict[str, int] = Field(default_factory=dict)
    upload_as: UploadAs | None = None  # required before plan; never preset (researcher, 2026-12-09)
    dest_path: str | None = None  # under docs/; required before plan
    base_version: int | None = None  # the version it was edited from, as the uploader says (decision 120)
    note: str | None = None
    # current documents this file probably updates (match.py, decision 95): a suggestion, never applied by itself
    matches: list[Match] = Field(default_factory=list)
    override: SensitiveOverride | None = None  # cleared when the bytes are replaced (from_check makes a new file)

    def blocked_kinds(self) -> list[str]:
        """Flagged kinds no person has overridden: the file cannot be committed while there are any."""
        return sorted(set(self.sensitive) - set(self.override.kinds if self.override else []))

    @classmethod
    def from_check(cls, file_id: str, filename: str, check: ContentCheck) -> JobFile:
        return cls(file_id=file_id, filename=filename, size=check.size, sha256=check.sha256, sensitive=check.sensitive)


class StageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    exit_code: int
    seconds: float
    summary: dict[str, Any] = Field(default_factory=dict)  # a few numbers from the stage's JSON summary
    error: str | None = None  # last stderr lines when the stage failed


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    done: int | None = None
    total: int | None = None


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: JobKind
    status: JobStatus = "draft"
    step: str | None = None  # the current (or failed) step of a running job
    created_at: str
    updated_at: str
    run_id: str
    files: list[JobFile] = Field(default_factory=list)
    deletes: list[DeleteEntry] = Field(default_factory=list)  # decision 117
    plan: dict[str, Any] | None = None  # plan.PlanResult as JSON
    confirmation: Confirmation | None = None
    commit: dict[str, Any] | None = None  # store.CommitResult as JSON
    stages: list[StageRecord] = Field(default_factory=list)
    progress: Progress | None = None
    diff: dict[str, Any] | None = None  # what the job changed in the graph files
    decision: dict[str, Any] | None = None  # needs_decision: what was measured (DEPENDS round)
    error: str | None = None
    retryable: bool = False
    snapshot_taken: bool = False
    committed: bool = False  # docs/ and the versions file were changed
    reached_g5: bool = False  # Neo4j was loaded at least once by this job (rollback loads it again)
    purge: dict[str, Any] | None = None  # a purge job: {doc_id, order, reason} (decision 101)
    purged_versions: list[str] = Field(default_factory=list)  # `<doc_id>@<order>` purged from this job's folders

    def file(self, file_id: str) -> JobFile:
        for f in self.files:
            if f.file_id == file_id:
                return f
        raise UploadRejected(f"job {self.job_id} has no file {file_id}", status=404)


def transition(job: Job, to: JobStatus) -> None:
    if to not in TRANSITIONS[job.status]:
        raise UploadRejected(f"job {job.job_id} is {job.status}; it cannot become {to}", status=409)
    job.status = to
    job.updated_at = now_utc()


# ---------------------------------------------------------------- storage


def job_seq(job_id: str) -> int:
    """The sequence number of a job id: jobs are ordered by it, never by the time part (QA-005)."""
    return int(job_id.rsplit("-", 1)[1])


def new_job_id(kb: KBPaths, now: datetime | None = None) -> str:
    """<UTC time, 20261209T034000Z>-<sequence, 4 digits or more>. The sequence counts every job ever made here: it is
    read from `_kb/job_seq` (or the job folders, whichever is higher), and the job folder is created, under the lock
    guard, so two processes never get the same number (QA-006) and a clock moved back never reorders jobs."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    with kb_guard(kb):
        seq_file = kb.kb / JOB_SEQ
        try:
            last = int(seq_file.read_text(encoding="utf-8").strip())
        except (FileNotFoundError, ValueError):
            last = 0
        if kb.jobs.is_dir():
            last = max([last, *(job_seq(p.name) for p in kb.jobs.iterdir() if JOB_ID.match(p.name))])
        job_id = f"{stamp}-{last + 1:04d}"
        kb.job(job_id).root.mkdir(parents=True)  # reserved: a folder with this number now exists
        stage_bytes(seq_file, str(last + 1).encode("ascii"))
    return job_id


def save_job(kb: KBPaths, job: Job) -> None:
    job.updated_at = now_utc()
    stage_bytes(kb.job(job.job_id).job_file, job.model_dump_json(indent=2).encode("utf-8"))


def load_job(kb: KBPaths, job_id: str) -> Job:
    if not JOB_ID.match(job_id):
        raise UploadRejected(f"not a job id: {job_id!r}", status=404)
    path = kb.job(job_id).job_file
    if not path.exists():
        raise UploadRejected(f"no job {job_id}", status=404)
    return Job.model_validate_json(path.read_text(encoding="utf-8"))


def list_jobs(kb: KBPaths, limit: int | None = None) -> list[Job]:
    """Newest first."""
    if not kb.jobs.is_dir():
        return []
    found = (p.name for p in kb.jobs.iterdir() if JOB_ID.match(p.name) and (p / "job.json").exists())
    ids = sorted(found, key=job_seq, reverse=True)
    return [load_job(kb, i) for i in ids[:limit]]


# ---------------------------------------------------------------- lock


class LockInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    pid: int
    created_at: str
    # when the holding process started (QA-008, decision 110): after a reboot a live program may have the same pid
    pid_started: str | None = None


def read_lock(kb: KBPaths) -> LockInfo | None:
    try:
        return LockInfo.model_validate_json(kb.lock.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:  # half-written lock: treat as held by nobody alive
        return LockInfo(job_id="?", pid=-1, created_at="?")


LOCK_GUARD = "LOCK.guard"


@contextmanager
def kb_guard(kb: KBPaths) -> Iterator[None]:
    """An OS file lock on `_kb/LOCK.guard` around reading, removing and creating LOCK, so two processes never both
    see a stale LOCK, remove it and each create their own. The OS frees it when the process ends."""
    kb.kb.mkdir(parents=True, exist_ok=True)
    fd = os.open(kb.kb / LOCK_GUARD, os.O_CREAT | os.O_RDWR)
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)  # retries for about 10 s, then OSError
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def acquire_lock(kb: KBPaths, job_id: str) -> None:
    """Create LOCK; 409 when another job holds it. A lock left by a process that ended is taken over, and so is a
    lock of the same job held by this process (retry); the same job held by another live process is refused."""
    info = LockInfo(job_id=job_id, pid=os.getpid(), created_at=now_utc(), pid_started=process_started(os.getpid()))
    with kb_guard(kb):
        held = read_lock(kb)
        if held is not None:
            ours = held.job_id == job_id and held.pid == os.getpid()
            if not ours and holder_alive(held):
                raise UploadRejected(f"the knowledge base is busy: job {held.job_id} holds the lock", status=409)
            kb.lock.unlink(missing_ok=True)
        try:
            fd = os.open(kb.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:  # a process that does not take the guard (an older version)
            raise UploadRejected("the knowledge base is busy: another job took the lock", status=409) from None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(info.model_dump_json())


def release_lock(kb: KBPaths, job_id: str) -> None:
    with kb_guard(kb):
        held = read_lock(kb)
        if held is not None and held.job_id == job_id:
            kb.lock.unlink(missing_ok=True)


def process_started(pid: int) -> str | None:
    """When the process with this id started, as an opaque string to compare; None when it cannot be read."""
    try:
        if sys.platform == "win32":
            import ctypes

            kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - windll exists only on Windows
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            times = [ctypes.c_ulonglong() for _ in range(4)]  # creation, exit, kernel, user (FILETIME)
            ok = kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times))
            kernel32.CloseHandle(handle)
            return str(times[0].value) if ok else None
        stat = f"/proc/{pid}/stat"
        if os.path.exists(stat):
            with open(stat, encoding="utf-8") as f:
                return f.read().rsplit(")", 1)[1].split()[19]  # field 22, starttime (the name may hold spaces)
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return None


def holder_alive(held: LockInfo) -> bool:
    """Is the process that took this lock still running? Its pid must be alive and, when the lock recorded the
    start time, have the same start time (else the pid was given to another program, e.g. after a reboot)."""
    if not pid_alive(held.pid):
        return False
    if held.pid_started is None:  # a lock from before decision 110
        return True
    now = process_started(held.pid)
    return now is None or now == held.pid_started


def pid_alive(pid: int) -> bool:
    """Is a process with this id running? (os.kill(pid, 0) would terminate it on Windows, so not used there.)"""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes

        kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - windll exists only on Windows (mypy elsewhere)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ---------------------------------------------------------------- knowledge base state


class KBState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kb_state: KBStateName = "in_sync"
    pending_sections: list[str] = Field(default_factory=list)  # sections added or changed since the last DEPENDS
    last_job: str | None = None
    updated_at: str | None = None


def load_state(kb: KBPaths) -> KBState:
    if not kb.state.exists():
        return KBState()
    return KBState.model_validate_json(kb.state.read_text(encoding="utf-8"))


def save_state(kb: KBPaths, state: KBState) -> None:
    state.updated_at = now_utc()
    state.pending_sections = sorted(set(state.pending_sections))
    stage_bytes(kb.state, json.dumps(state.model_dump(), indent=2, sort_keys=True).encode("utf-8"))


def require_idle(kb: KBPaths) -> KBState:
    """A new job may start only when the knowledge base is not updating and no job waits for a person (409)."""
    state = load_state(kb)
    if state.kb_state == "updating":
        raise UploadRejected(f"the knowledge base is updating (job {state.last_job})", status=409)
    if state.kb_state == "stale":
        raise UploadRejected(
            f"job {state.last_job} failed or waits for a decision; retry, decide or roll it back first", status=409
        )
    return state


ROLLBACK_STEP = "rollback"  # job.step of a job whose rollback started and has not finished (QA-001)


def interrupted_jobs(kb: KBPaths) -> list[Job]:
    """Jobs left `running`, or in a rollback that started (step `rollback`, not yet failed), by a process that is
    gone (crash, killed server), oldest first."""
    held = read_lock(kb)
    out = []
    for job in reversed(list_jobs(kb)):
        rolling_back = job.step == ROLLBACK_STEP and job.status in ("succeeded", "needs_decision")
        if job.status != "running" and not rolling_back:
            continue
        if held is not None and held.job_id == job.job_id and holder_alive(held):
            continue
        out.append(job)
    return out

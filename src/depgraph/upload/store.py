"""Files of the knowledge base: names and paths, checks of uploaded bytes, collisions with `docs/`, staging, the
atomic commit into `docs/` with backup and history, and restoring from the backup.

The folder `<dataset>/_kb/` (`KBPaths`) is never read by G0, which reads only `docs/`, `dataset.yaml` and the site
folder. Bytes are never changed: ingest already turns CRLF into LF and drops a BOM when it reads a file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from depgraph.core.config import UPLOAD_LOCK
from depgraph.core.errors import DepgraphError
from depgraph.core.files import replace_file, sha256_file

MAX_PATH_CHARS = 200
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
FORBIDDEN_CHARS = set('<>:"|?*')
BACKUP_MANIFEST = "manifest.json"
Detected = Literal["new_knowledge", "existing_knowledge_update"]


class UploadRejected(DepgraphError):
    """An upload request that cannot be accepted as it is (exit code 2). `status` is the HTTP code the API sends:
    409 conflict, 413 too large, 415 not markdown / not UTF-8, 422 a bad name or setting."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- folders


@dataclass(frozen=True)
class KBPaths:
    """Everything the upload system keeps for one dataset folder."""

    dataset_root: Path
    versions: Path  # `dataset.versions` of the config, normally <dataset>/_kb/versions.jsonl
    docs_dir: str = "docs"

    @property
    def docs(self) -> Path:
        return self.dataset_root / self.docs_dir

    @property
    def kb(self) -> Path:
        return self.dataset_root / "_kb"

    @property
    def lock(self) -> Path:
        return self.dataset_root.joinpath(*UPLOAD_LOCK)

    @property
    def state(self) -> Path:
        return self.kb / "state.json"

    @property
    def jobs(self) -> Path:
        return self.kb / "jobs"

    @property
    def history(self) -> Path:
        return self.kb / "history"

    def job(self, job_id: str) -> JobPaths:
        return JobPaths(self.jobs / job_id)


@dataclass(frozen=True)
class JobPaths:
    root: Path

    @property
    def job_file(self) -> Path:
        return self.root / "job.json"

    @property
    def incoming(self) -> Path:
        return self.root / "incoming"

    @property
    def preview(self) -> Path:
        return self.root / "preview"

    @property
    def backup(self) -> Path:
        return self.root / "backup"

    @property
    def snapshot(self) -> Path:
        return self.root / "snapshot"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def incoming_file(self, file_id: str) -> Path:
        return self.incoming / f"{file_id}.md"


# ---------------------------------------------------------------- names and paths


def _check_component(part: str, what: str) -> None:
    if not part or part in (".", ".."):
        raise UploadRejected(f"{what}: empty, '.' or '..' path parts are not allowed")
    if any(ord(c) < 32 or ord(c) == 127 for c in part):
        raise UploadRejected(f"{what}: control characters are not allowed")
    bad = sorted(FORBIDDEN_CHARS & set(part))
    if bad:
        raise UploadRejected(f"{what}: characters {''.join(bad)} are not allowed")
    if part != part.strip():  # D7: one rule for every part, refused rather than trimmed
        raise UploadRejected(f"{what}: {part!r} starts or ends with a space; remove it")
    if part.endswith("."):
        raise UploadRejected(f"{what}: a name may not end with a dot")
    if part.split(".", 1)[0].strip().upper() in WINDOWS_RESERVED:
        raise UploadRejected(f"{what}: {part!r} is a reserved name on Windows")


def normalize_filename(name: str) -> str:
    """The file name a client sent, as it is stored: Unicode NFC, any leading folders removed, `.md` required."""
    base = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    _check_component(base, f"file name {name!r}")
    if not base.lower().endswith(".md") or len(base) <= 3:
        raise UploadRejected(f"file name {name!r}: only .md files are accepted", status=415)
    if len(base) > MAX_PATH_CHARS:
        raise UploadRejected(f"file name {name!r}: longer than {MAX_PATH_CHARS} characters")
    return base


def normalize_dest_path(path: str) -> str:
    """A path under `docs/` (posix, relative): NFC, no `..`, no absolute path, each part a valid name, `.md`."""
    p = unicodedata.normalize("NFC", path)
    if "\\" in p:
        raise UploadRejected(f"path {path!r}: use '/' between folders")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise UploadRejected(f"path {path!r}: must be relative to docs/")
    parts = p.split("/")
    for part in parts:
        _check_component(part, f"path {path!r}")
    if not parts[-1].lower().endswith(".md") or len(parts[-1]) <= 3:
        raise UploadRejected(f"path {path!r}: only .md files are accepted", status=415)
    if len(p) > MAX_PATH_CHARS:
        raise UploadRejected(f"path {path!r}: longer than {MAX_PATH_CHARS} characters")
    return p


def spelled_as_in_docs(docs: Path, path: str) -> str:
    """`path` (normalised, NFC) with each part spelled as docs/ has it: a folder or file whose name is the same
    after NFC keeps its own bytes (a page made by old macOS, or unzipped from it, is NFD), so that page's doc_id
    is found and it can be updated (QA-013)."""
    cur, out = docs, []
    for part in path.split("/"):
        try:
            names = {e.name for e in cur.iterdir()}
        except OSError:
            names = set()
        if part not in names:
            part = next((n for n in sorted(names) if unicodedata.normalize("NFC", n) == part), part)
        out.append(part)
        cur = cur / part
    return "/".join(out)


def check_not_nested(path: str, docs: Path, docs_dir: str) -> None:
    """Refuse `docs/guide/a.md`: the path is already under docs/, so the file would land in docs/docs/. Only the
    first folder counts (`api/docs/a.md` is a real sub-folder), case-insensitive as on macOS and Windows; an
    existing docs/docs/ is kept as it is."""
    first, _, rest = path.partition("/")
    if rest and first.casefold() == docs_dir.casefold() and not (docs / first).is_dir():
        raise UploadRejected(f"path {path!r}: it is already relative to {docs_dir}/; write {rest!r}")


def path_key(path: str) -> str:
    """Two paths with the same key collide: they differ only in letter case (Windows and macOS file systems)."""
    return unicodedata.normalize("NFC", path).casefold()


# ---------------------------------------------------------------- content


# common shapes of secrets and personal data; only the kind and count are reported, never the text.
# re.ASCII: a Thai letter is not a word character, so `\b` still finds `ติดต่อjohn@example.com` (Thai has no spaces)
A = re.ASCII
SENSITIVE_PATTERNS: dict[str, re.Pattern[str]] = {
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", A),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b", A),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b", A),
    "bearer_token": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*", A),
    "secret_assignment": re.compile(
        # no `\b` before the word: DB_PASSWORD, client_secret, accessToken; a YAML key alone on its line
        # with another key under it (`serviceAccountToken:`) has no value
        r"(?i)(?:(?:api[_-]?key|secret(?:[_-]?(?:access[_-]?)?key)?|password|passwd|token)\b|รหัสผ่าน)"
        r"[\"']?\s*[:=](?![ \t]*\n\s*[\w.-]+:(?:\s|$))\s*(?![\"'`]?\$[({])[\"'`]?[^\s\"'`<>]{8,}",
        A,
    ),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", A),
    "sk_api_key": re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}", A),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}", A),
    "email_address": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", A),
    # Unicode \d: Thai digits too. Spaces or dashes between groups, as printed on the card. A hex neighbour
    # (or `abcd-` / `-abcd` as in a uid) means the digits are part of a hash, a decimal point part of a number.
    "thai_national_id": re.compile(
        r"(?<![\dA-Fa-f])(?<![0-9A-Fa-f]{4}-)(?<!\d\.)"
        r"\d[- ]?\d{4}[- ]?\d{5}[- ]?\d{2}[- ]?\d"
        r"(?![\dA-Fa-f])(?!-[0-9A-Fa-f]{4})(?!\.\d)"
    ),
    "thai_mobile_number": re.compile(r"(?<![\dA-Fa-f+])(?:\+66[- ]?|0)[689]\d[- ]?\d{3}[- ]?\d{4}(?![\dA-Fa-f])"),
}


def thai_id_checksum_ok(match: str) -> bool:
    """A Thai national ID's 13th digit is (11 - sum(digit_i * (14 - i)) mod 11) mod 10 over the first 12 digits;
    most 13-digit numbers (timestamps, other ids) fail it."""
    d = [int(c) for c in match if c.isdigit()]
    return len(d) == 13 and (11 - sum(x * (13 - i) for i, x in enumerate(d[:12])) % 11) % 10 == d[12]


# a match is counted only if its check passes (patterns not listed: every match counts)
SENSITIVE_CHECKS: dict[str, Callable[[str], bool]] = {"thai_national_id": thai_id_checksum_ok}


class ContentCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str
    size: int
    sensitive: dict[str, int] = Field(default_factory=dict)  # kind -> matches (warn before commit; plan 7)


def check_content(data: bytes, max_bytes: int) -> ContentCheck:
    """Size, strict UTF-8 (a leading BOM allowed), no NUL byte, not a PDF; and a scan for secrets / personal data."""
    if len(data) > max_bytes:
        raise UploadRejected(f"file is {len(data):,} bytes; the limit is {max_bytes:,}", status=413)
    if not data.strip():
        raise UploadRejected("file is empty")
    if b"\x00" in data:
        raise UploadRejected("file contains a NUL byte (not a text file)", status=415)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise UploadRejected(f"file is not UTF-8 (byte {e.start})", status=415) from None
    if text.lstrip("\ufeff \t\r\n").startswith("%PDF-"):  # an all-ASCII PDF passes the checks above (FM-02)
        raise UploadRejected("file is a PDF, not markdown; convert it to .md first", status=415)
    return ContentCheck(sha256=hashlib.sha256(data).hexdigest(), size=len(data), sensitive=scan(text))


def scan(text: str) -> dict[str, int]:
    """{kind: matches} of secrets / personal data in `text`."""
    return {
        k: n
        for k, rx in SENSITIVE_PATTERNS.items()
        if (n := sum(1 for m in rx.finditer(text) if SENSITIVE_CHECKS.get(k, bool)(m.group(0))))
    }


def check_note(label: str, text: str) -> None:
    """Free text a person types (a reason) is kept in versions.jsonl and loaded into the graph: refuse it when it
    looks like it holds secrets or personal data. The message names the kinds, never the matched text."""
    if found := scan(text):
        raise UploadRejected(
            f"the {label} looks like it holds {', '.join(sorted(found))}; reword it without that value", status=422
        )


# ---------------------------------------------------------------- collisions with docs/


class Collision(BaseModel):
    """How one file relates to what is in `docs/` now."""

    model_config = ConfigDict(extra="forbid")

    detected_as: Detected
    unchanged: bool = False  # same path, same bytes: nothing to commit
    existing_path: str | None = None  # the path in docs/ it replaces (exact path; case collisions are refused)
    same_content_at: list[str] = Field(default_factory=list)  # other paths with the same bytes (warning)


def detect(dest_path: str, sha256: str, current: Mapping[str, str]) -> Collision:
    """Compare a file going to `dest_path` with `current` (sha256 by path under docs/).

    A path that differs from an existing one only in letter case is refused (409): on the machines that run this
    it would be the same file."""
    key = path_key(dest_path)
    same_key = [p for p in current if path_key(p) == key and p != dest_path]
    if same_key and dest_path not in current:  # twins already in docs/ are each updated at their own path (QA-014)
        raise UploadRejected(
            f"path {dest_path!r} differs from the existing {same_key[0]!r} only in letter case; "
            f"upload to {same_key[0]!r} to update it",
            status=409,
        )
    twins = sorted(p for p, h in current.items() if h == sha256 and p != dest_path)
    if dest_path in current:
        return Collision(
            detected_as="existing_knowledge_update",
            unchanged=current[dest_path] == sha256,
            existing_path=dest_path,
            same_content_at=twins,
        )
    return Collision(detected_as="new_knowledge", same_content_at=twins)


def check_destinations(dest_paths: Iterable[str]) -> None:
    """Two files of one job may not go to the same path (letter case ignored)."""
    seen: dict[str, str] = {}
    for p in dest_paths:
        k = path_key(p)
        if k in seen:
            raise UploadRejected(f"two files go to the same path: {seen[k]!r} and {p!r}", status=409)
        seen[k] = p


def docs_sha256(docs: Path) -> dict[str, str]:
    """sha256 of every file under docs/, by posix path (the same as the corpus manifest's `inputs`)."""
    if not docs.is_dir():
        return {}
    return {p.relative_to(docs).as_posix(): sha256_file(p) for p in sorted(docs.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------- staging


def stage_bytes(target: Path, data: bytes) -> None:
    """Write bytes atomically (temp file in the same folder + os.replace)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    replace_file(tmp, target)


def _copy_atomic(src: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    shutil.copyfile(src, tmp)
    replace_file(tmp, target)


# ---------------------------------------------------------------- commit, history, restore


class CommitItem(BaseModel):
    """One file to write into docs/. `previous_order` is the version number of the file it replaces (history name)."""

    model_config = ConfigDict(extra="forbid")

    dest_path: str
    source: Path  # the staged bytes (incoming/<file_id>.md)
    sha256: str
    previous_order: int | None = None  # None for a new document


class BackupManifest(BaseModel):
    """What a commit changed, written to backup/ before docs/ is touched, so a crash can be undone."""

    model_config = ConfigDict(extra="forbid")

    replaced: list[str] = Field(default_factory=list)  # paths under docs/ whose old bytes are in backup/docs/
    added: list[str] = Field(default_factory=list)  # paths that did not exist before
    history: list[str] = Field(default_factory=list)  # files written under history/, relative to it
    deleted: list[str] = Field(default_factory=list)  # paths removed from docs/; old bytes in backup/docs/
    extra: dict[str, bool] = Field(default_factory=dict)  # other backed-up files: name -> existed before


class CommitResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    written: list[str]
    history_paths: dict[str, str]  # dest_path -> path of its previous version under history/ (relative to it)


def history_name(dest_path: str, order: int, created_at: str, sha256: str) -> str:
    """history/<path of the document>/v0001__<UTC time>__<sha256 first 8>.md, relative to history/."""
    stamp = re.sub(r"[^0-9TZ]", "", created_at.replace("+00:00", "Z"))
    return f"{dest_path}/v{order:04d}__{stamp}__{sha256[:8]}.md"


def commit_files(
    kb: KBPaths, backup: Path, items: list[CommitItem], created_at: str, deletes: Mapping[str, int] | None = None
) -> CommitResult:
    """Write every item into docs/: the old file is copied to backup/ and history/, the new bytes are written with a
    temp file + os.replace and checked by sha256. If anything fails, every change is undone from the backup and
    the error is raised again. `deletes`: path -> current version number of each document to remove;
    its bytes go to backup/ and history/ like a replaced file."""
    check_destinations(i.dest_path for i in items)
    deletes = deletes or {}
    docs = kb.docs
    manifest = BackupManifest(extra=(read_backup_manifest(backup) or BackupManifest()).extra)  # keep backup_file()s
    plan: list[tuple[CommitItem, Path, str | None]] = []
    for it in items:
        target = docs.joinpath(*it.dest_path.split("/"))
        hist = None
        if target.exists():
            if it.previous_order is None:
                raise UploadRejected(f"{it.dest_path} exists in docs/ but has no version to replace", status=409)
            old_sha = sha256_file(target)
            hist = history_name(it.dest_path, it.previous_order, created_at, old_sha)
            manifest.replaced.append(it.dest_path)
            manifest.history.append(hist)
        else:
            manifest.added.append(it.dest_path)
        plan.append((it, target, hist))
    gone: list[tuple[Path, str]] = []
    for p, order in sorted(deletes.items()):
        target = docs.joinpath(*p.split("/"))
        if not target.is_file():
            raise UploadRejected(f"{p} is not in docs/; nothing to delete", status=409)
        hist = history_name(p, order, created_at, sha256_file(target))
        manifest.deleted.append(p)
        manifest.history.append(hist)
        gone.append((target, hist))
    backup.mkdir(parents=True, exist_ok=True)
    for p in manifest.replaced + manifest.deleted:  # backup first, so the manifest never names a file not saved
        _copy_atomic(docs.joinpath(*p.split("/")), backup / "docs" / p)
    _write_manifest(backup, manifest)

    result = CommitResult(written=[], history_paths={})
    try:
        for it, target, hist in plan:
            if sha256_file(it.source) != it.sha256:
                raise UploadRejected(f"staged file for {it.dest_path} changed after it was checked", status=409)
            if hist is not None:
                _copy_atomic(target, kb.history / hist)
                result.history_paths[it.dest_path] = hist
            _copy_atomic(it.source, target)
            if sha256_file(target) != it.sha256:
                raise OSError(f"{it.dest_path}: written bytes do not match the upload")
            result.written.append(it.dest_path)
        for (target, hist), p in zip(gone, manifest.deleted, strict=True):
            _copy_atomic(target, kb.history / hist)
            result.history_paths[p] = hist
            target.unlink()
            _prune_empty(target.parent, docs)
    except BaseException:
        restore_files(kb, backup)
        raise
    return result


def _write_manifest(backup: Path, manifest: BackupManifest) -> None:
    stage_bytes(backup / BACKUP_MANIFEST, json.dumps(manifest.model_dump(), indent=2, sort_keys=True).encode())


def read_backup_manifest(backup: Path) -> BackupManifest | None:
    path = backup / BACKUP_MANIFEST
    if not path.exists():
        return None
    return BackupManifest.model_validate_json(path.read_text(encoding="utf-8"))


def backup_file(backup: Path, name: str, path: Path) -> None:
    """Save another file the job will change (versions.jsonl, state.json) under backup/kb/<name>; a file that does
    not exist yet is recorded as absent, so restoring removes it."""
    manifest = read_backup_manifest(backup) or BackupManifest()
    if name in manifest.extra:
        return  # keep the first copy: it is the state before the job
    existed = path.exists()
    if existed:
        _copy_atomic(path, backup / "kb" / name)
    manifest.extra[name] = existed
    _write_manifest(backup, manifest)


def restore_file(backup: Path, name: str, path: Path) -> None:
    """Put back a file saved with `backup_file` (or remove it if it did not exist)."""
    manifest = read_backup_manifest(backup)
    if manifest is None or name not in manifest.extra:
        return
    if manifest.extra[name]:
        _copy_atomic(backup / "kb" / name, path)
    else:
        path.unlink(missing_ok=True)


def restore_files(kb: KBPaths, backup: Path) -> None:
    """Undo a commit: put the replaced files back, remove the added ones and the history files it wrote.

    Idempotent, so it can run again after a crash in the middle of a restore."""
    manifest = read_backup_manifest(backup)
    if manifest is None:
        return
    docs = kb.docs
    for p in manifest.replaced + manifest.deleted:
        saved = backup / "docs" / p
        if saved.exists():
            _copy_atomic(saved, docs.joinpath(*p.split("/")))
    for p in manifest.added:
        target = docs.joinpath(*p.split("/"))
        target.unlink(missing_ok=True)
        _prune_empty(target.parent, docs)
    for h in manifest.history:
        target = kb.history.joinpath(*h.split("/"))
        target.unlink(missing_ok=True)
        _prune_empty(target.parent, kb.history)


def _prune_empty(folder: Path, stop: Path) -> None:
    """Remove empty folders from `folder` up to (not including) `stop`."""
    stop = stop.resolve()
    cur = folder.resolve()
    while cur != stop and stop in cur.parents:
        try:
            cur.rmdir()
        except OSError:
            return
        cur = cur.parent

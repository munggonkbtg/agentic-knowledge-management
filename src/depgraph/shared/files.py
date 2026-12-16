"""Files every stage reads and writes: content hashes and JSON(L) files. Knows nothing about the run config."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- JSON / JSONL
# JSONL read/write. Writes are validated, sorted by id and atomic (temp file + rename).

log = logging.getLogger("depgraph")

REPLACE_TRIES, REPLACE_WAIT = 10, 0.05


def replace_file(tmp: Path, target: Path) -> None:
    """os.replace, retried: on Windows it fails (WinError 5) while another thread or process has `target` open,
    e.g. the viewer reading job.json while the upload worker saves progress."""
    for i in range(REPLACE_TRIES):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if i == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT)


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(iter_jsonl(path))


def write_jsonl(path: Path, records: Iterable[BaseModel | dict], model: type[BaseModel] | None, sort_key: str) -> int:
    """Validate every record against `model`, sort by `sort_key`, write atomically. Returns the count."""
    rows: list[dict[str, Any]] = []
    for r in records:
        if isinstance(r, BaseModel):
            r = r.model_dump(mode="json")
        if model is not None:
            r = model.model_validate(r).model_dump(mode="json")
        rows.append(r)
    rows.sort(key=lambda r: r[sort_key])
    keys = [r[sort_key] for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError(f"{path.name}: duplicate {sort_key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    replace_file(tmp, path)
    log.debug("wrote %d rows to %s", len(rows), path)
    return len(rows)


def write_jsonl_ordered(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Write rows as given (order and key order kept, no validation), atomically. For the corpus files, whose
    layout matches kms-dataset v0.2 byte for byte."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    replace_file(tmp, path)
    log.debug("wrote %d rows to %s", n, path)
    return n


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    replace_file(tmp, path)


def sha256_by_name(root: Path, paths: Iterable[Path]) -> dict[str, str | None]:
    """{path relative to `root`: sha256, or None for a file that is not there}."""
    return {p.relative_to(root).as_posix(): sha256_file(p) if p.is_file() else None for p in paths}


def changed_files(root: Path, recorded: dict[str, str | None]) -> list[str]:
    """The names whose file is no longer the one `sha256_by_name` recorded."""
    now = sha256_by_name(root, [root / name for name in recorded])
    return [name for name, sha in recorded.items() if now[name] != sha]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")

"""Files every stage reads and writes: content hashes, JSON(L) files and the run record runs/<run_id>/config.json."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import subprocess
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from depgraph.config import Config


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- JSON / JSONL
# JSONL read/write. Writes are validated, sorted by id and atomic (temp file + rename).

log = logging.getLogger("depgraph")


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
    os.replace(tmp, path)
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
    os.replace(tmp, path)
    log.debug("wrote %d rows to %s", n, path)
    return n


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- run record
# runs/<run_id>/config.json: effective config, code commit and dataset folder (+ its git commit, if any).


def _git(repo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def git_info(repo: Path) -> dict[str, Any]:
    status = _git(repo, "status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git(repo, "rev-parse", "HEAD"),
        "tag": _git(repo, "describe", "--tags", "--exact-match"),
        "dirty": bool(status) if status is not None else None,
    }


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_stage(cfg: Config, stage: str, extra: dict[str, Any] | None = None) -> Path:
    """Merge this stage's record into runs/<run_id>/config.json and return its path."""
    path = cfg.run_dir / "config.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    code_root = cfg.config_file.parent.parent
    data["run_id"] = cfg.run_id
    data["config"] = cfg.dump()
    data["code"] = git_info(code_root)
    data["dataset"] = {"root": str(cfg.dataset.root), **git_info(cfg.dataset.root)}
    data["host"] = {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()}
    data.setdefault("stages", {})[stage] = {
        "finished_at": now_utc(),
        "code_commit": data["code"]["commit"],
        **(extra or {}),
    }
    write_json(path, data)
    return path

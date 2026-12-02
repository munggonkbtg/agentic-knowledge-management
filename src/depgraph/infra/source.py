"""Read a dataset folder: `dataset.yaml`, the raw files under `docs/`, the site files a dialect needs.

Read-only: nothing here opens a file for writing. Text is decoded as UTF-8 (bad bytes replaced) with CRLF turned
into LF, the same as kms-dataset read its git blobs, so line spans and ids do not depend on the platform. A leading
BOM is dropped (kms-dataset kept it, but no K8s file has one, so v0.2 parity is unaffected).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from depgraph.core.dataset_spec import DatasetSpec

SPEC_FILE = "dataset.yaml"


@dataclass
class Source:
    root: Path
    spec: DatasetSpec
    spec_sha256: str | None  # None when the folder has no dataset.yaml
    files: list[str]  # every file under docs/, relative, posix, sorted
    file_sha256: dict[str, str] = field(default_factory=dict)

    @property
    def docs(self) -> Path:
        return self.root / self.spec.docs_dir

    def doc_id(self, rel: str) -> str:
        return self.spec.id_prefix + rel

    def read(self, rel: str) -> str:
        return decode(self.docs.joinpath(*rel.split("/")).read_bytes())

    def site_file(self, rel: str) -> str | None:
        p = self.root / self.spec.site_dir / rel
        return decode(p.read_bytes()) if p.is_file() else None


def decode(data: bytes) -> str:
    """UTF-8 (bad bytes replaced), a leading byte-order mark dropped (it would hide `---` front matter), CRLF -> LF."""
    return data.decode("utf-8", "replace").removeprefix("﻿").replace("\r\n", "\n")


def load_spec(root: Path) -> tuple[DatasetSpec, str | None]:
    p = root / SPEC_FILE
    if not p.is_file():
        return DatasetSpec(name=root.name), None
    raw = p.read_bytes()
    data = yaml.safe_load(decode(raw)) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{p}: expected a mapping")
    data.setdefault("name", root.name)
    return DatasetSpec.model_validate(data), hashlib.sha256(raw).hexdigest()


def open_source(root: Path) -> Source:
    """List and fingerprint a dataset folder. Raises if `docs/` is missing."""
    root = root.resolve()
    spec, spec_sha = load_spec(root)
    docs = root / spec.docs_dir
    if not docs.is_dir():
        raise FileNotFoundError(f"no {spec.docs_dir}/ folder (a dataset is <folder>/{spec.docs_dir}/**/*.md)")
    files = sorted(p.relative_to(docs).as_posix() for p in docs.rglob("*") if p.is_file())
    sha = {f: hashlib.sha256(docs.joinpath(*f.split("/")).read_bytes()).hexdigest() for f in files}
    return Source(root=root, spec=spec, spec_sha256=spec_sha, files=files, file_sha256=sha)

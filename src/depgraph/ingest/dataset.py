"""The dataset folder: `dataset.yaml` (what the folder says about itself), which files are documents, and
reading the files.

`dataset.yaml` is data, not code.

A dataset is a folder `<root>/docs/**` of raw markdown, an optional `<root>/dataset.yaml` and an optional
`<root>/<site_dir>/` with raw site files a dialect needs (e.g. Hugo's `i18n/en.toml`). Without `dataset.yaml` every
field below takes its default: plain CommonMark, ids = paths relative to `docs/`, every `*.md` file in scope.
Unknown keys are an error, like the run config.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

DialectName = Literal["commonmark", "hugo"]


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceInfo(_Spec):
    """Where the raw files came from (recorded, never fetched)."""

    repo: str | None = None
    sha: str | None = None  # written to documents.jsonl as `snapshot_sha`
    date: str | None = None
    path: str | None = None  # folder inside the source repo that `docs/` mirrors


class ScopeRules(_Spec):
    """Which files under `docs/` are documents. Globs are relative to `docs/` (`**` crosses folders)."""

    include: list[str] = Field(default_factory=lambda: ["**/*.md"])
    exclude: list[str] = Field(default_factory=list)
    exclude_front_matter_true: list[str] = Field(default_factory=list)  # e.g. [draft, headless]
    exclude_readme: bool = False  # leave out README* files (they document the folder, not the subject)


class HugoOptions(_Spec):
    """Hugo site layout. K8s values live in the K8s dataset.yaml, not in code."""

    content_root: str = "content/en/"  # doc ids start with this; stripped to build page URLs
    docs_url_prefix: str = "/docs/"  # site paths below this are internal links
    site_hosts: list[str] = Field(default_factory=list)  # absolute URLs on these hosts are internal links
    i18n_file: str | None = "i18n/en.toml"  # under site_dir: UI strings for note labels and headings
    redirects_file: str | None = None  # under site_dir: Netlify `_redirects` rules (exact and `*` splats)
    glossary_dir: str | None = None  # doc id prefix of glossary pages (glossary_tooltip targets)
    api_reference_prefix: str | None = None  # site path the api-reference shortcode points into
    wrappers: list[str] = Field(
        default_factory=lambda: [
            "note", "caution", "warning", "alert", "tabs", "tab", "table", "details", "mermaid",
            "highlight", "pageinfo", "codenew-wrapper",
        ]
    )  # fmt: skip
    labelled_wrappers: dict[str, str] = Field(
        default_factory=lambda: {"note": "note", "caution": "caution", "warning": "warning"}
    )  # shortcode -> i18n key of its label ("Note:")
    link_like: list[str] = Field(default_factory=lambda: ["glossary_tooltip", "ref", "relref", "api-reference", "link"])


class LinkOptions(_Spec):
    """Link rules for every dialect (links.py, decision 118). All optional: the defaults need no configuration."""

    base_paths: list[str] = Field(default_factory=list)  # site prefixes before the doc path, e.g. ["docs"]
    site_hosts: list[str] = Field(default_factory=list)  # absolute URLs on these hosts are links into the dataset
    learn_base_paths: bool = True  # learn the prefixes from the corpus's own links as well


class DatasetSpec(_Spec):
    name: str
    version: str | None = None
    license: str | None = None
    domain: str | None = None  # subject of the documents, for prompts that need it (e.g. "Kubernetes")
    docs_dir: str = "docs"
    site_dir: str = "_site"
    id_prefix: str = ""  # doc_id = id_prefix + path relative to docs/ (keeps ids stable across moves)
    dialect: DialectName = "commonmark"
    tokenizer: str | None = None  # obsolete (tiktoken encoding before decision 86); ignored, kms-dataset still sets it
    source: SourceInfo = SourceInfo()
    scope: ScopeRules = ScopeRules()
    hugo: HugoOptions = HugoOptions()
    links: LinkOptions = LinkOptions()


# ---------------------------------------------------------------- scope
# Which files of a dataset are documents (ported from kms-dataset `corpus.scope_reason`, rules now data).


@lru_cache(maxsize=256)
def glob_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path glob: `**/` = any folders (or none), `**` = anything, `*` = within a folder, `?` = one char."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(path: str, patterns: list[str]) -> str | None:
    """The first pattern that matches `path`, or None."""
    return next((p for p in patterns if glob_regex(p).match(path)), None)


def scope_reason(rel_path: str, front_matter: dict[str, Any], rules: ScopeRules) -> str | None:
    """None if the file (path relative to docs/) is a document in scope, else a short reason."""
    if matches(rel_path, rules.include) is None:
        return "not_included"
    hit = matches(rel_path, rules.exclude)
    if hit is not None:
        return f"excluded:{hit}"
    for k in rules.exclude_front_matter_true:
        if front_matter.get(k) is True:
            return f"front_matter:{k}"
    if rules.exclude_readme and rel_path.rsplit("/", 1)[-1].upper().startswith("README"):
        return "readme"
    return None


# ---------------------------------------------------------------- reading the folder
# Read a dataset folder: `dataset.yaml`, the raw files under `docs/`, the site files a dialect needs.
#
# Read-only: nothing here opens a file for writing. Text is decoded as UTF-8 (bad bytes replaced) with CRLF turned
# into LF, the same as kms-dataset read its git blobs, so line spans and ids do not depend on the platform. A leading
# BOM is dropped (kms-dataset kept it, but no K8s file has one, so v0.2 parity is unaffected).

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
    """List and fingerprint a dataset folder. Raises FileNotFoundError if the folder or its `docs/` is missing."""
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError("folder does not exist (create it and put the .md files in its docs/ folder)")
    spec, spec_sha = load_spec(root)
    docs = root / spec.docs_dir
    if not docs.is_dir():
        raise FileNotFoundError(
            f"no {spec.docs_dir}/ folder (a dataset is <folder>/{spec.docs_dir}/**/*.md; put the .md files in {docs})"
        )
    files = sorted(p.relative_to(docs).as_posix() for p in docs.rglob("*") if p.is_file())
    sha = {f: hashlib.sha256(docs.joinpath(*f.split("/")).read_bytes()).hexdigest() for f in files}
    return Source(root=root, spec=spec, spec_sha256=spec_sha, files=files, file_sha256=sha)

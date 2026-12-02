"""`dataset.yaml`: what a dataset folder says about itself (data, not code).

A dataset is a folder `<root>/docs/**` of raw markdown, an optional `<root>/dataset.yaml` and an optional
`<root>/<site_dir>/` with raw site files a dialect needs (e.g. Hugo's `i18n/en.toml`). Without `dataset.yaml` every
field below takes its default: plain CommonMark, ids = paths relative to `docs/`, every `*.md` file in scope.
Unknown keys are an error, like the run config.
"""

from __future__ import annotations

from typing import Literal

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


class DatasetSpec(_Spec):
    name: str
    version: str | None = None
    license: str | None = None
    domain: str | None = None  # subject of the documents, for prompts that need it (e.g. "Kubernetes")
    docs_dir: str = "docs"
    site_dir: str = "_site"
    id_prefix: str = ""  # doc_id = id_prefix + path relative to docs/ (keeps ids stable across moves)
    dialect: DialectName = "commonmark"
    tokenizer: str = "o200k_base"  # tiktoken encoding for units.n_tokens
    source: SourceInfo = SourceInfo()
    scope: ScopeRules = ScopeRules()
    hugo: HugoOptions = HugoOptions()

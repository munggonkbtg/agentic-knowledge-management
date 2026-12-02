"""Dialect-free markdown helpers (ported from kms-dataset `mdtext.py` / `parse.py`; behaviour kept byte for byte)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

import yaml
from markdown_it import MarkdownIt

MD = MarkdownIt("commonmark").enable("table")

_FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.S)
_WS_RE = re.compile(r"(?<=\S)[ \t]{2,}")
_CUSTOM_ID_RE = re.compile(r"\s*\{#([^}]+)\}\s*$")


def split_front_matter(text: str) -> tuple[dict[str, Any], str, str | None]:
    """Return (front_matter, body, error). TOML (+++) front matter is reported as an error and left in the body."""
    if text.startswith("+++"):
        return {}, text, "toml_front_matter"
    m = _FM_RE.match(text)
    if not m:
        return {}, text, "no_front_matter"
    try:
        fm = yaml.safe_load(m.group(1)) or {}
        if not isinstance(fm, dict):
            return {}, text[m.end() :], "front_matter_not_mapping"
        return fm, text[m.end() :], None
    except yaml.YAMLError:
        return {}, text[m.end() :], "front_matter_yaml_error"


def clean(text: str, is_code: bool = False) -> str:
    """Normalisation after dialect rendering: drop HTML comments, trailing spaces, runs of spaces (not in code),
    3+ blank lines; strip; NFC."""
    t = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = [ln.rstrip() for ln in t.split("\n")]
    if not is_code:
        lines = [_WS_RE.sub(" ", ln) for ln in lines]
    t = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
    if not is_code:
        t = t.strip()
    return unicodedata.normalize("NFC", t)


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).lower()
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"[\s_]+", "-", s).strip("-") or "x"


def heading_anchor(text: str) -> str:
    """GitHub-style auto heading id (also Hugo/goldmark's default)."""
    s = text.lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def custom_heading_id(raw_heading: str) -> tuple[str, str | None]:
    """Split `Title {#id}` into ("Title", "id")."""
    m = _CUSTOM_ID_RE.search(raw_heading)
    custom = m.group(1).strip().lstrip("#") if m else None
    return _CUSTOM_ID_RE.sub("", raw_heading), custom


def reference_defs(body: str) -> dict[str, Any]:
    """Reference-style link definitions (`[s]: /url`) of a whole document."""
    env: dict[str, Any] = {}
    MD.parse(body, env)
    refs: dict[str, Any] = env.get("references", {})
    return refs


def classify_href(href: str, docs_url_prefix: str | None = None, site_hosts: tuple[str, ...] = ()) -> str:
    """Kind of a link target. `docs_url_prefix`/`site_hosts` mark site paths and absolute URLs that stay inside."""
    if not href:
        return "empty"
    if href.startswith("#"):
        return "same_page_anchor"
    parts = urlsplit(href)
    if parts.scheme in ("http", "https"):
        if parts.netloc.lower() in site_hosts and docs_url_prefix and parts.path.startswith(docs_url_prefix):
            return "absolute_url_to_docs"
        return "external"
    if parts.scheme:
        return f"scheme_{parts.scheme}"
    if docs_url_prefix and href.startswith(docs_url_prefix):
        return "site_path_docs"
    if href.startswith("/"):
        return "site_path_other"
    return "relative"

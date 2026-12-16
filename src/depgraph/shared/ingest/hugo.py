"""Hugo dialect (ported from kms-dataset v0.2 `parse.py`, `mdtext.py`, `links.py`, `graph.extract_links`).

- Shortcodes: wrappers (note, tabs, ...) are dropped or replaced by their i18n label; `heading` by its i18n string;
  link-like ones by their text; the rest by a named placeholder `[[name k="v"]]`. `{{</* x */>}}` stays literal.
- Links: markdown, HTML <a>, `{{< ref >}}` / `relref` (also inside a link destination), glossary_tooltip,
  api-reference and link shortcodes.
- Resolution: page URLs from file paths (`content/en/docs/a/b.md` -> `/docs/a/b/`), front matter `url`, `slug`,
  `aliases`, optional Netlify redirects and the glossary folder. Site-specific values come from `HugoOptions`.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from depgraph.shared.ingest.dataset import HugoOptions
from depgraph.shared.ingest.dialects import Dialect, Link, SiteData
from depgraph.shared.ingest.markdown import classify_href, default_anchor_of, markdown_and_html_links

SHORTCODE_RE = re.compile(r"\{\{([<%])\s*(/?)\s*([A-Za-z0-9_\-./]+)(.*?)\s*[>%]\}\}", re.S)
_PARAM_RE = re.compile(r'([A-Za-z_][\w\-]*)\s*=\s*"([^"]*)"')
_POS_PARAM_RE = re.compile(r'"([^"]*)"')
_ESCAPED_RE = re.compile(r"\{\{([<%])/\*(.*?)\*/([>%])\}\}", re.S)
_COMMENT_RE = re.compile(r"\{\{<\s*comment\s*>\}\}.*?\{\{<\s*/comment\s*>\}\}", re.S)
_COMMENT_OPEN_RE = re.compile(r"\{\{<\s*comment\s*>\}\}")
REF_SC_RE = re.compile(r'\{\{[<%]\s*(rel)?ref\s+"([^"]*)"\s*[>%]\}\}')


@dataclass(frozen=True)
class Shortcode:
    name: str
    closing: bool
    delim: str  # "<" or "%"
    params: dict[str, str]
    positional: tuple[str, ...]
    raw: str


def _shortcode(m: re.Match[str]) -> Shortcode:
    args = m.group(4)
    return Shortcode(
        m.group(3),
        bool(m.group(2)),
        m.group(1),
        dict(_PARAM_RE.findall(args)),
        tuple(_POS_PARAM_RE.findall(_PARAM_RE.sub("", args))),
        m.group(0),
    )


def find_shortcodes(body: str) -> list[Shortcode]:
    return [_shortcode(m) for m in SHORTCODE_RE.finditer(body)]


def _placeholder(sc: Shortcode) -> str:
    args = [f'{k}="{v}"' for k, v in sorted(sc.params.items())] + [f'"{p}"' for p in sc.positional]
    return "[[" + " ".join([sc.name, *args]) + "]]"


def render_shortcodes(text: str, i18n: Mapping[str, str], opts: HugoOptions, stats: Counter[str] | None = None) -> str:
    st: Counter[str] = stats if stats is not None else Counter()
    wrappers, labelled, link_like = set(opts.wrappers), opts.labelled_wrappers, set(opts.link_like)
    escaped: list[str] = []

    def protect(m: re.Match[str]) -> str:
        escaped.append("{{" + m.group(1) + m.group(2) + m.group(3) + "}}")
        st["group:escaped_literal"] += 1
        return f"\x00{len(escaped) - 1}\x00"

    text = _ESCAPED_RE.sub(protect, text)
    n_comments = len(_COMMENT_RE.findall(text))
    if n_comments:
        st["group:comment_removed"] += n_comments
        text = _COMMENT_RE.sub("", text)

    def repl(m: re.Match[str]) -> str:
        sc = _shortcode(m)
        name = sc.name
        if sc.closing:
            return ""
        st[f"name:{name}"] += 1
        if name in wrappers:
            st["group:wrapper"] += 1
            key = labelled.get(name)
            return (i18n.get(key, name.capitalize() + ":") + " ") if key else ""
        if name == "heading":
            st["group:heading"] += 1
            hkey = (sc.positional or ("",))[0] + "_heading"
            return i18n.get(hkey, (sc.positional or ("",))[0])
        if name in link_like:
            st["group:link"] += 1
            if name == "glossary_tooltip":
                return sc.params.get("text") or sc.params.get("term_id", "")
            if name in ("ref", "relref"):
                return (sc.positional or ("",))[0]
            return sc.params.get("text") or sc.params.get("page") or sc.params.get("url", "")
        st["group:placeholder"] += 1
        return _placeholder(sc)

    text = SHORTCODE_RE.sub(repl, text)
    return re.sub("\x00(\\d+)\x00", lambda m: escaped[int(m.group(1))], text)


def tag_only(raw: str, wrappers: set[str]) -> bool:
    """True if the text is only wrapper shortcode tags, HTML comments and whitespace.

    Placeholder shortcodes (code_sample, include, ...) stand for content and stay as blocks."""
    rest = SHORTCODE_RE.sub(lambda m: "" if (m.group(2) or m.group(3) in wrappers) else m.group(0), raw)
    rest = re.sub(r"<!--.*?-->", "", rest, flags=re.S)
    return not rest.strip() and "{{" in raw


def only_closers(raw: str) -> bool:
    rest = SHORTCODE_RE.sub(lambda m: "" if m.group(2) else m.group(0), raw)
    return not rest.strip() and "{{" in raw


def unsplittable(raw: str) -> list[tuple[int, int]]:
    """(start, end) of each comment and tag: markdown may see a new block inside one (a list in a comment, a line
    starting with `>}}`), but rendered in pieces it would stay in the text (decision 119).

    A match that holds a second opener is an unclosed tag that ran into the next one. It is left out, so G1's
    coverage check still stops on the text rendering would drop there."""
    found = [m for m in _COMMENT_RE.finditer(raw) if len(_COMMENT_OPEN_RE.findall(m.group(0))) == 1]
    found += [m for r in (SHORTCODE_RE, _ESCAPED_RE) for m in r.finditer(raw) if m.group(0).count("{{") == 1]
    return [m.span() for m in found]


def parse_i18n(text: str | None) -> dict[str, str]:
    """English UI strings (`[key]` then `other = "..."`) from a Hugo i18n TOML file."""
    if not text:
        return {}
    out: dict[str, str] = {}
    key = None
    for line in text.splitlines():
        m = re.match(r"^\[([^\]]+)\]", line)
        if m:
            key = m.group(1)
            continue
        m = re.match(r'^\s*other\s*=\s*"(.*)"\s*$', line)
        if m and key:
            out[key] = m.group(1)
    return out


# ---------------------------------------------------------------- URLs


def doc_url(doc_id: str, content_root: str) -> str:
    """Hugo URL of a content file: content/en/docs/a/b.md -> /docs/a/b/."""
    p = doc_id[len(content_root) :] if doc_id.startswith(content_root) else doc_id
    p = re.sub(r"\.(md|html)$", "", p)
    if p.endswith("/_index") or p.endswith("/index"):
        p = p.rsplit("/", 1)[0]
    return "/" + p.strip("/") + "/"


def normalize_url_path(path: str) -> str:
    path = re.sub(r"\.md$", "", path)
    path = posixpath.normpath(path) if path else path
    if path in (".", ""):
        return "/"
    if not path.endswith("/"):
        path += "/"
    if not path.startswith("/"):
        path = "/" + path
    return path.lower()


def resolve_href(href: str, page_url: str, opts: HugoOptions) -> tuple[str | None, str | None]:
    """(normalized target URL, anchor) for an internal href, else (None, None)."""
    kind = classify_href(href, opts.docs_url_prefix, tuple(opts.site_hosts))
    parts = urlsplit(href)
    anchor = parts.fragment or None
    if kind in ("site_path_docs", "absolute_url_to_docs"):
        return normalize_url_path(parts.path), anchor
    if kind == "relative":
        base = page_url if page_url.endswith("/") else page_url + "/"
        # Hugo pages behave like directories: "../x/" from /docs/a/b/ -> /docs/a/x/
        return normalize_url_path(posixpath.join(base, parts.path)), anchor
    if kind == "same_page_anchor":
        return normalize_url_path(page_url), anchor
    return None, None


def build_url_index(front_matter: Mapping[str, dict[str, Any]], content_root: str) -> dict[str, str]:
    """URL path (lowercase) -> doc_id from file paths, then front matter url, slug and aliases (first one wins)."""
    idx: dict[str, str] = {}

    def add(url: str, doc_id: str) -> None:
        idx.setdefault(normalize_url_path(url), doc_id)

    for doc_id in front_matter:
        add(doc_url(doc_id, content_root), doc_id)
    for doc_id, fm in front_matter.items():
        if isinstance(fm.get("url"), str):
            add(fm["url"], doc_id)
        if isinstance(fm.get("slug"), str):
            add(doc_url(doc_id, content_root).rstrip("/").rsplit("/", 1)[0] + "/" + fm["slug"], doc_id)
        for a in fm.get("aliases") or []:
            if isinstance(a, str):
                add(a, doc_id)
    return idx


def parse_redirects(text: str | None) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Netlify redirect rules: exact map + (prefix, target-prefix) splats."""
    if not text:
        return {}, []
    exact: dict[str, str] = {}
    splat: list[tuple[str, str]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0].startswith("#"):
            continue
        src, dst = parts[0], parts[1]
        if src.endswith("*"):
            splat.append((src[:-1].lower(), dst.replace(":splat", "")))
        else:
            exact[normalize_url_path(src)] = dst
    return exact, splat


class Resolver:
    def __init__(
        self,
        url_idx: dict[str, str],
        redirects: tuple[dict[str, str], list[tuple[str, str]]],
        glossary_ids: dict[str, str],
        opts: HugoOptions,
    ):
        self.url_idx = url_idx
        self.exact, self.splat = redirects
        self.glossary_ids = glossary_ids
        self.opts = opts

    def _lookup(self, url: str) -> tuple[str | None, str]:
        if url in self.url_idx:
            return self.url_idx[url], "url_index"
        for _ in range(5):  # follow redirect chains
            nxt = self.exact.get(url)
            if nxt is None:
                for src, dst in self.splat:
                    if url.startswith(src):
                        nxt = dst + url[len(src) :]
                        break
            if nxt is None or nxt.startswith("http"):
                break
            url = normalize_url_path(nxt.split("#")[0])
            if url in self.url_idx:
                return self.url_idx[url], "redirect"
        return None, "unresolved"

    def resolve(self, kind: str, val: str, doc_id: str) -> tuple[str | None, str]:
        """(target doc_id, method). Method `external` means outside the site."""
        o = self.opts
        if kind in ("external", "site_path_other", "empty") or kind.startswith("scheme_"):
            return None, "external"
        if kind.startswith("shortcode_glossary"):
            t = self.glossary_ids.get(val.lower())
            return (t, "glossary") if t else (None, "unresolved")
        if kind == "shortcode_api-reference":
            if not o.api_reference_prefix:
                return None, "unresolved"
            return self._lookup(normalize_url_path(o.api_reference_prefix + val.removesuffix(".md")))
        root = o.docs_url_prefix.strip("/")  # "docs"
        if kind in ("shortcode_ref", "shortcode_relref"):
            if val.startswith("#"):
                return doc_id, "url_index"
            if val.startswith("/") or val.startswith(root + "/"):
                url, _ = resolve_href("/" + root + "/" + val.lstrip("/").removeprefix(root + "/"), "/", o)
            else:
                # Hugo ref resolves relative paths against the file's directory
                file_dir = doc_url(doc_id.rsplit("/", 1)[0] + "/x.md", o.content_root).rsplit("/", 2)[0] + "/"
                url, _ = resolve_href(val, file_dir, o)
            return self._lookup(url) if url else (None, "unresolved")
        url, _anchor = resolve_href(val, doc_url(doc_id, o.content_root), o)
        return self._lookup(url) if url else (None, "unresolved")


# ---------------------------------------------------------------- links


def extract_links(raw: str, refs: dict[str, Any], opts: HugoOptions) -> list[Link]:
    """Links in a piece of markdown: markdown (incl. reference-style), HTML <a>, link shortcodes.

    `{{< ref "x" >}}` used as a link destination is swapped for a space-free marker first, because markdown does
    not accept spaces in a bare link destination."""
    hosts = tuple(opts.site_hosts)
    src = REF_SC_RE.sub(lambda m: "kmsref:" + quote(m.group(2), safe=""), raw)

    def kind_href(href: str) -> tuple[str, str, str]:
        if href.startswith("kmsref:"):
            target = unquote(href[len("kmsref:") :])
            return "shortcode_ref", target, f'{{{{< ref "{target}" >}}}}'
        return classify_href(href, opts.docs_url_prefix, hosts), href, href

    out = markdown_and_html_links(src, refs, kind_href)
    for sc in find_shortcodes(raw):
        if sc.closing:
            continue
        if sc.name in ("glossary_tooltip", "glossary_definition"):
            out.append(
                {
                    "form": "shortcode",
                    "kind": f"shortcode_{sc.name}",
                    "href": sc.params.get("term_id", ""),
                    "anchor_text": sc.params.get("text", sc.params.get("term_id", "")),
                    "raw_link": sc.raw,
                }
            )
        elif sc.name == "api-reference":
            out.append(
                {
                    "form": "shortcode",
                    "kind": "shortcode_api-reference",
                    "href": sc.params.get("page", ""),
                    "anchor_text": sc.params.get("text", ""),
                    "raw_link": sc.raw,
                }
            )
        elif sc.name == "link":
            u = sc.params.get("url", "")
            out.append(
                {
                    "form": "shortcode",
                    "kind": classify_href(u, opts.docs_url_prefix, hosts),
                    "href": u,
                    "anchor_text": sc.params.get("text", ""),
                    "raw_link": sc.raw,
                }
            )
    return out


def anchor_of(ln: Link) -> str | None:
    if ln["kind"].startswith("shortcode_glossary") or ln["kind"] == "shortcode_api-reference":
        return None
    return default_anchor_of(ln)


def build(site: SiteData) -> Dialect:
    opts = site.spec.hugo
    i18n = parse_i18n(site.site_files.get(opts.i18n_file) if opts.i18n_file else None)
    redirects = parse_redirects(site.site_files.get(opts.redirects_file) if opts.redirects_file else None)
    glossary: dict[str, str] = {}
    if opts.glossary_dir:
        for doc_id in site.front_matter:  # file names first, then front-matter ids
            if doc_id.startswith(opts.glossary_dir):
                glossary[doc_id[len(opts.glossary_dir) : -3].lower()] = doc_id
        for doc_id, fm in site.front_matter.items():
            if doc_id.startswith(opts.glossary_dir) and isinstance(fm.get("id"), str):
                glossary.setdefault(fm["id"].lower(), doc_id)
    resolver = Resolver(build_url_index(site.front_matter, opts.content_root), redirects, glossary, opts)
    wrappers = set(opts.wrappers)
    return Dialect(
        name="hugo",
        render=lambda text, stats: render_shortcodes(text, i18n, opts, stats),
        tag_only=lambda raw: tag_only(raw, wrappers),
        only_closers=only_closers,
        unsplittable=unsplittable,
        extract_links=lambda raw, refs: extract_links(raw, refs, opts),
        resolve=resolver.resolve,
        anchor_of=anchor_of,
    )

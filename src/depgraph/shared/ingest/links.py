"""Links resolved the same way for every dataset, with no configuration (decision 118).

- Both sides are normalised before they are compared: percent-escapes, Unicode NFC (macOS writes NFD file names),
  `\\` separators, the extensions .md .mdx .markdown .html .htm, index files (_index, index, README), slashes.
- A relative link is tried from the file's folder and from the page's own URL (a pretty URL `/a/b/` makes `../x/`
  mean `/a/x/`); if the two name different documents the link is `ambiguous`.
- A site path (`/docs/a/b/`, or a URL on a host in `links.site_hosts`) may start with a site prefix. Prefixes are
  learned from the corpus's own links (`learn`): the shortest leading segments whose removal leaves an exact
  document path, kept when enough distinct links agree. `links.base_paths` in dataset.yaml adds fixed ones.
- Front matter names a page too: `url`, `permalink`, `aliases`, `redirect_from` (site paths), `slug` and `id`
  (in the page's folder unless they start with `/`). Page ids match exactly: 32-hex ids in file names (Notion
  exports), numeric or hex front matter ids (`page_id`, `id`, ... as Confluence exports write them).
- `[[Page]]`, `[[folder/Page#Heading|text]]` wikilinks (Obsidian, Foam) resolve by path, file name or title.

Nothing is guessed. Each step accepts one document; two or more stop the search with `ambiguous`. A link that only
a suffix of its path would match stays unresolved: on the 419 K8s pages suffix matching picked 17 wrong pages
where the learned prefix picked none (decision 118).
"""

from __future__ import annotations

import posixpath
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import unquote, urlsplit

PAGE_EXTS = (".md", ".mdx", ".markdown", ".html", ".htm")
INDEX_STEMS = frozenset({"_index", "index", "readme"})
ASSET_RE = re.compile(r"\.[a-z][a-z0-9]{1,4}$", re.I)  # .png .pdf .yaml; not "v1.2"
HEX32_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", re.I)
WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]*))?\]\]")
SITE_ALIAS_KEYS = ("url", "permalink", "aliases", "redirect_from")
FOLDER_ALIAS_KEYS = ("slug", "id")
PAGE_ID_KEYS = ("page_id", "pageId", "confluence_id", "notion_id", "id")
MIN_VOTES, MIN_SHARE = 3, 0.2  # a learned rule needs this many distinct links, and this share of those reaching a page


def clean(path: str) -> str:
    """Percent-escapes decoded, Unicode NFC, `/` separators."""
    return unicodedata.normalize("NFC", unquote(path)).replace("\\", "/")


def stem(path: str) -> str:
    """`a/b.md` -> `a/b`, `/a/b/` -> `a/b`, `a/index.html` -> `a/index` (no slashes at the ends)."""
    p = path.strip("/")
    low = p.lower()
    for ext in PAGE_EXTS:
        if low.endswith(ext):
            return p[: -len(ext)].rstrip("/")
    return p


def folder_of_index(s: str) -> str | None:
    """The folder an index file stands for (`a/README` -> `a`, `README` -> ``), else None."""
    head, _, last = s.rpartition("/")
    return head if last.lower() in INDEX_STEMS else None


def page_dir(rel: str) -> str:
    """The folder a page's pretty URL acts as: `a/b.md` -> `a/b`, `a/_index.md` -> `a`."""
    s = stem(rel)
    f = folder_of_index(s)
    return s if f is None else f


def _values(v: Any) -> list[str]:
    items = v if isinstance(v, list) else [v]
    return [str(x) for x in items if isinstance(x, (str, int)) and not isinstance(x, bool) and str(x).strip()]


def _page_id(key: str, value: str) -> bool:
    """A front matter value that is an opaque page id (not a name like Docusaurus's `id: intro`)."""
    return key != "id" or (value.isdigit() and len(value) >= 4) or HEX32_RE.fullmatch(value) is not None


class LinkResolver:
    """Built once per ingest from every markdown file's id and front matter (dialects.build_dialect)."""

    def __init__(
        self,
        front_matter: Mapping[str, dict[str, Any]],
        id_prefix: str = "",
        base_paths: Iterable[str] = (),
        site_hosts: Iterable[str] = (),
        learn_base_paths: bool = True,
    ):
        self.prefix = id_prefix
        self.fixed = [b.strip("/") for b in base_paths if b.strip("/")]
        self.base_paths = list(self.fixed)
        self.site_hosts = {h.lower() for h in site_hosts}
        self.learn_enabled = learn_base_paths
        self.stems: dict[str, set[str]] = defaultdict(set)
        self.folders: dict[str, set[str]] = defaultdict(set)
        self.folded: dict[str, set[str]] = defaultdict(set)
        self.alias: dict[str, set[str]] = defaultdict(set)
        self.names: dict[str, set[str]] = defaultdict(set)
        self.page_ids: dict[str, set[str]] = defaultdict(set)
        for doc_id in sorted(front_matter):
            s = stem(clean(doc_id[len(id_prefix) :]))
            self.stems[s].add(doc_id)
            self.folded[s.casefold()].add(doc_id)
            f = folder_of_index(s)
            if f is not None:
                self.folders[f].add(doc_id)
                self.folded[f.casefold()].add(doc_id)
            name = s.rpartition("/")[2]
            self.names[name.casefold()].add(doc_id)
            for h in HEX32_RE.findall(name):
                self.page_ids[h.lower()].add(doc_id)
            fm = front_matter[doc_id] or {}
            if isinstance(fm.get("title"), str):
                self.names[" ".join(fm["title"].split()).casefold()].add(doc_id)
            folder = (f if f is not None else s).rpartition("/")[0]
            for k in SITE_ALIAS_KEYS:
                for v in _values(fm.get(k)):
                    if ":" not in v:  # Jekyll permalink patterns (`/:title/`) name no single page
                        self.alias[stem(clean(v if v.startswith("/") else posixpath.join(folder, v)))].add(doc_id)
            for k in FOLDER_ALIAS_KEYS:
                for v in _values(fm.get(k)):
                    if not (k == "id" and _page_id(k, v)):
                        self.alias[stem(clean(v if v.startswith("/") else posixpath.join(folder, v)))].add(doc_id)
            for k in PAGE_ID_KEYS:
                for v in _values(fm.get(k)):
                    if _page_id(k, v):
                        self.page_ids[v.lower()].add(doc_id)

    # ------------------------------------------------------------ lookups

    def _exact(self, s: str) -> set[str]:
        """Pages at path `s`: the file, else the folder's index file (`b/index.html` finds `b/_index.md` too)."""
        f = folder_of_index(s)
        return self.stems.get(s) or self.folders.get(s) or (self.folders.get(f) if f is not None else None) or set()

    def _site_path(self, href: str) -> str | None:
        """The path of a site link (`/a/b`, or an http(s) URL on a site host), else None."""
        parts = urlsplit(href)
        if parts.scheme in ("http", "https") or parts.netloc:
            return parts.path if parts.netloc.lower() in self.site_hosts else None
        if parts.scheme:
            return None
        return parts.path if parts.path.startswith("/") else None

    def is_site_url(self, href: str) -> bool:
        return bool(urlsplit(href).netloc) and self._site_path(href) is not None

    # ------------------------------------------------------------ learning

    def _prefix_votes(self, paths: Iterable[str]) -> Counter[str]:
        """Votes per prefix: each distinct path votes for the shortest leading segments whose removal leaves an
        exact document path ("" when it is one already). A path to a page the dataset does not hold votes for
        nothing, so a partial copy of a site (a few of its pages) learns its prefix as well as the whole site."""
        votes: Counter[str] = Counter()
        for p in sorted(set(paths)):
            segs = p.split("/") if p else []
            for i in range(max(len(segs), 1)):  # shortest prefix first; a whole path is never a prefix of the root
                if self._exact("/".join(segs[i:])):
                    votes["/".join(segs[:i])] += 1
                    break
        return votes

    def learn(self, hrefs: Iterable[str]) -> dict[str, int]:
        """Learn the site's own hosts, then its path prefixes, from the corpus's links. Returns what was kept
        (`site_host:<host>`, `base_path:<prefix>`) with the number of distinct links that agreed. A rule is kept
        when at least MIN_VOTES distinct links agree on it and they are at least MIN_SHARE of the links that
        reach a page at all (so two competing prefixes are not both taken on a few links each)."""
        if not self.learn_enabled:
            return {}
        hrefs = list(hrefs)
        kept: dict[str, int] = {}
        by_host: dict[str, set[str]] = defaultdict(set)
        for h in hrefs:
            parts = urlsplit(h)
            if parts.scheme in ("http", "https") and parts.netloc and parts.netloc.lower() not in self.site_hosts:
                by_host[parts.netloc.lower()].add(stem(clean(parts.path)))
        for host, paths in sorted(by_host.items()):
            votes = self._prefix_votes(paths)
            best = max(votes.values(), default=0)
            if best >= MIN_VOTES and best >= MIN_SHARE * sum(votes.values()):
                self.site_hosts.add(host)
                kept[f"site_host:{host}"] = best
        votes = self._prefix_votes(stem(clean(p)) for h in hrefs if (p := self._site_path(h)) is not None)
        total = sum(n for b, n in votes.items() if b)
        learned = [
            (b, n)
            for b, n in sorted(votes.items(), key=lambda x: (-x[1], x[0]))
            if b and n >= MIN_VOTES and n >= MIN_SHARE * total
        ]
        self.base_paths = self.fixed + [b for b, _ in learned if b not in self.fixed]
        kept.update({f"base_path:{b}": n for b, n in learned})
        return kept

    # ------------------------------------------------------------ resolving

    def resolve(self, kind: str, href: str, doc_id: str) -> tuple[str | None, str]:
        """(target doc_id, method), or (None, why): external, ambiguous, asset, outside_root, unresolved."""
        if kind == "wikilink":
            return self._wikilink(href, doc_id)
        if not href.strip():
            return None, "external"
        site = self._site_path(href)
        parts = urlsplit(href)
        if site is None and (parts.scheme or parts.netloc):
            # a 32-hex page id is unique on any host (a notion.so URL of an exported page); numbers are not
            found = _one([("page_id", self.page_ids.get(h.lower(), set())) for h in HEX32_RE.findall(parts.path)])
            return found if found is not None and found[0] is not None else (None, "external")
        path = clean(site or "/") if site is not None else clean(parts.path)  # `https://site.io` is the site root
        if not path:
            return doc_id, "same_page"
        rel = clean(doc_id[len(self.prefix) :])
        outside = False
        if path.startswith("/"):
            p = path.strip("/")
            first = [("path", p)]
            based = [("base_path", p[len(b) :].lstrip("/")) for b in self.base_paths if (p + "/").startswith(b + "/")]
            candidates = [first, based]
        else:
            first = []
            # `x.md` names a file, read from the file's folder; `x/`, `x` or `x.html` may be a pretty URL too
            bases = [("path", posixpath.dirname(rel))]
            if not path.lower().endswith(PAGE_EXTS[:3]):
                bases.append(("page_relative", page_dir(rel)))
            for method, base in bases:
                joined = posixpath.normpath(posixpath.join(base, path)) if base else posixpath.normpath(path)
                if joined == ".." or joined.startswith("../"):
                    outside = True
                    continue
                first.append((method, "" if joined == "." else joined))
            candidates = [first]
        flat = [p for stage in candidates for _, p in stage]
        ids = sorted(
            {t.lower() for p in flat for t in HEX32_RE.findall(p)}
            | {s for p in flat for s in p.split("/") if s.isdigit()}
        )
        stages = (  # built one at a time: most links stop at the first
            *(lambda st=st: [(m, self._exact(stem(p))) for m, p in st] for st in candidates),
            lambda: [("alias", self.alias.get(stem(p), set())) for p in flat],
            lambda: [("page_id", self.page_ids.get(i, set())) for i in ids],
            lambda: [("casefold", self.folded.get(stem(p).casefold(), set())) for p in flat],
        )
        for stage in stages:
            found = _one(stage())
            if found is not None:
                return found
        if any(ASSET_RE.search(p) and not p.lower().endswith(PAGE_EXTS) for p in flat):
            return None, "asset"
        return None, "outside_root" if outside and not flat else "unresolved"

    def _wikilink(self, href: str, doc_id: str) -> tuple[str | None, str]:
        name = clean(href.partition("#")[0]).strip()
        if not name:
            return doc_id, "same_page"
        rel = clean(doc_id[len(self.prefix) :])
        s = stem(name)
        here = stem(posixpath.normpath(posixpath.join(posixpath.dirname(rel), name)))
        for stage in (
            [("wikilink", self._exact(here)), ("wikilink", self._exact(s))],
            [("wikilink", self.folded.get(here.casefold(), set())), ("wikilink", self.folded.get(s.casefold(), set()))],
            [("wikilink", self.names.get(" ".join(s.rpartition("/")[2].split()).casefold(), set()))],
        ):
            found = _one(stage)
            if found is not None:
                return found
        return None, "unresolved"


def _one(stage: list[tuple[str, set[str]]]) -> tuple[str | None, str] | None:
    """The stage's answer: one document (with the first method that found it), `ambiguous`, or None (no match)."""
    docs = {d for _, ds in stage for d in ds}
    if not docs:
        return None
    if len(docs) > 1:
        return None, "ambiguous"
    return next(iter(docs)), next(m for m, ds in stage if ds)


# ---------------------------------------------------------------- wikilinks and anchors


def extract_wikilinks(raw: str) -> list[dict[str, str]]:
    """`[[Page]]`, `[[Page#Heading|text]]` outside code (embeds `![[x]]` are not links)."""
    from depgraph.shared.ingest.markdown import without_code

    out = []
    for m in WIKILINK_RE.finditer(without_code(raw)):
        target, text = m.group(1).strip(), m.group(2)
        out.append(
            {
                "form": "wikilink",
                "kind": "wikilink",
                "href": target,
                "anchor_text": (text or target.partition("#")[0]).strip(),
                "raw_link": m.group(0),
            }
        )
    return out


def mkdocs_slug(text: str) -> str:
    """Python-Markdown `toc` default slug (MkDocs): ASCII only, punctuation dropped, spaces and dashes as one `-`."""
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^\w\s-]", "", s).strip().lower()
    return re.sub(r"[-\s]+", "-", s)


def text_key(text: str) -> str:
    """A heading named by its text, as `[[Page#Heading text]]` does."""
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


HTML_ID_RE = re.compile(r"""<[a-z][^>]*?\s(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)


def match_anchor(fragment: str, exact: Mapping[str, str], other: Mapping[str, set[str]]) -> str | None:
    """The section a #fragment names: the section's own anchor first, then other names if only one section has it."""
    f = unicodedata.normalize("NFC", fragment)
    hit = exact.get(f.lower())
    if hit:
        return hit
    for key in (f.lower(), text_key(f)):
        secs = other.get(key, set())
        if len(secs) == 1:
            return next(iter(secs))
    return None

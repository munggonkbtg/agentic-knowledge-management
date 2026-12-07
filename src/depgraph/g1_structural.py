"""G1: structural nodes and edges.

Inputs: this run's corpus (output/<run_id>/corpus/units.jsonl, edges.jsonl, written by g0) and the optional
holdout file (`dataset.holdout`, kms-dataset link_masks.jsonl format).
Outputs (output/<run_id>/): nodes.jsonl, edges_structural.jsonl, edges_out_of_scope.jsonl, stats/g1_structural.json.

- Nodes: units of type document and section whose doc is in scope. Masked links are removed from their text
  first (the link becomes its anchor text, in the source unit and every ancestor; decision 51), so the hidden
  URL reaches neither the embeddings, the LLM nor Neo4j. `content_hash` is recomputed for changed text;
  `n_tokens` stays the dataset's count of the unmasked text.
- CONTAINS: dataset edges document -> section and section -> section only.
- REFERENCES: masked links removed first (by dataset edge_id); source and target lifted to the enclosing
  section; a link to a whole page points at the page's `_intro` section (first section by order if none);
  duplicates merged with `count`. Links to pages outside the scope go to edges_out_of_scope.jsonl.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from depgraph.core.config import Config
from depgraph.core.errors import CheckFailed
from depgraph.shared.common import MEASURED_DATA, record_stage, stats_header
from depgraph.shared.files import sha256_text, write_json, write_jsonl
from depgraph.shared.ingest.corpus import corpus_inputs, load_corpus
from depgraph.shared.schemas import Edge, Node, OutOfScopeLink, edge_id

G1_VERSION = "g1-v2"  # bump when the logic changes; part of the resume fingerprint (v2: masked links out of text)
STRUCTURAL = ("document", "section")
INTRO_SUFFIX = "#_intro"


@dataclass
class G1Result:
    nodes: list[Node]
    edges: list[Edge]
    out_of_scope: list[OutOfScopeLink]
    counts: dict[str, Any] = field(default_factory=dict)


def enclosing_structural(units: dict[str, dict], unit_id: str) -> str:
    """Walk parent_id up from a block unit to the nearest section (or document)."""
    cur = unit_id
    seen: set[str] = set()
    while units[cur]["unit_type"] not in STRUCTURAL:
        if cur in seen:
            raise ValueError(f"parent cycle at {cur}")
        seen.add(cur)
        parent = units[cur].get("parent_id")
        if parent is None:
            raise ValueError(f"block {cur} has no structural ancestor")
        cur = parent
    return cur


def page_section(doc_id: str, sections_by_doc: dict[str, list[dict]]) -> str:
    """Section that stands for a whole page: `<doc>#_intro`, else the first section by order."""
    secs = sections_by_doc.get(doc_id) or []
    ids = {s["unit_id"] for s in secs}
    if doc_id + INTRO_SUFFIX in ids:
        return doc_id + INTRO_SUFFIX
    if not secs:
        raise ValueError(f"document {doc_id} has no sections")
    return min(secs, key=lambda s: (s["order"], s["unit_id"]))["unit_id"]


def to_section(units: dict[str, dict], unit_id: str, sections_by_doc: dict[str, list[dict]]) -> str:
    """Map any unit (block, section, document) to a section id."""
    u = enclosing_structural(units, unit_id)
    if units[u]["unit_type"] == "document":
        return page_section(units[u]["doc_id"], sections_by_doc)
    return u


def build_structural(
    units: dict[str, dict],
    edges: list[dict],
    masks: list[dict],
    scope_docs: list[str],
    run_id: str,
    needs_truncation: Callable[[str], bool],
) -> G1Result:
    scope = set(scope_docs)
    masked_ids = {m["edge_id"] for m in masks}
    c: Counter[str] = Counter()
    sections_by_doc: dict[str, list[dict]] = defaultdict(list)
    for u in units.values():
        if u["unit_type"] == "section":
            sections_by_doc[u["doc_id"]].append(u)

    nodes = _build_nodes(units, masks, scope, run_id, needs_truncation, c)
    node_ids = {n.node_id for n in nodes}
    out_edges = _build_contains(units, edges, node_ids, run_id, c)
    groups, out_of_scope = _group_references(units, edges, scope, masked_ids, sections_by_doc, run_id, c)
    out_edges += _lift_references(units, groups, run_id, c)
    c["masks_total_in_dataset"] = len(masked_ids)
    return G1Result(nodes=nodes, edges=out_edges, out_of_scope=out_of_scope, counts=dict(c))


def _build_nodes(
    units: dict[str, dict],
    masks: list[dict],
    scope: set[str],
    run_id: str,
    needs_truncation: Callable[[str], bool],
    c: Counter[str],
) -> list[Node]:
    """Document and Section nodes of the in-scope documents; masked links are removed from the text first."""
    masked, mask_counts = masked_texts(
        units, [m for m in masks if units.get(m["source_unit_id"], {}).get("doc_id") in scope]
    )
    c.update(mask_counts)
    nodes = []
    for u in units.values():
        if u["unit_type"] not in STRUCTURAL or u["doc_id"] not in scope:
            continue
        text = masked.get(u["unit_id"], u["text"])
        changed = u["unit_id"] in masked
        c["nodes_text_masked"] += changed
        nodes.append(
            Node(
                node_id=u["unit_id"],
                node_type="Document" if u["unit_type"] == "document" else "Section",
                doc_id=u["doc_id"],
                heading_path=u["heading_path"],
                order=u["order"],
                text=text,
                content_hash=sha256_text(text) if changed else u["content_hash"],
                n_tokens=u["n_tokens"],
                truncated_for_embedding=needs_truncation(text) if u["unit_type"] == "section" else False,
                parent_id=u.get("parent_id"),
                run_id=run_id,
            )
        )
    return nodes


def _build_contains(
    units: dict[str, dict], edges: list[dict], node_ids: set[str], run_id: str, c: Counter[str]
) -> list[Edge]:
    """Dataset CONTAINS edges from a document or section to a section, both of them nodes."""
    out: list[Edge] = []
    for e in edges:
        if e["edge_type"] != "CONTAINS":
            continue
        s, t = units.get(e["source"]), units.get(e["target"])
        if s is None or t is None or s["unit_type"] not in STRUCTURAL or t["unit_type"] != "section":
            continue
        if e["source"] not in node_ids or e["target"] not in node_ids:
            continue
        out.append(
            Edge(
                edge_id=edge_id("CONTAINS", e["source"], e["target"]),
                edge_type="CONTAINS",
                source=e["source"],
                target=e["target"],
                cross_document=False,
                method="dataset",
                run_id=run_id,
            )
        )
        c["contains_" + s["unit_type"] + "_section"] += 1
    return out


def _group_references(
    units: dict[str, dict],
    edges: list[dict],
    scope: set[str],
    masked_ids: set[str],
    sections_by_doc: dict[str, list[dict]],
    run_id: str,
    c: Counter[str],
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[OutOfScopeLink]]:
    """Dataset REFERENCES links from in-scope sources, lifted to (source section, target section) groups.

    Masked links are dropped, links into documents outside the scope are returned as OutOfScopeLink, and links
    within one section are dropped."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    out_of_scope: list[OutOfScopeLink] = []
    for e in edges:
        if e["edge_type"] != "REFERENCES":
            continue
        src = units.get(e["source"])
        if src is None or src["doc_id"] not in scope:
            continue
        c["references_dataset_in_scope_source"] += 1
        if e["edge_id"] in masked_ids:
            c["references_masked_removed"] += 1
            continue
        tgt = units.get(e["target"])
        if tgt is None:
            c["references_unresolved_target"] += 1
            continue
        s_sec = to_section(units, e["source"], sections_by_doc)
        if tgt["doc_id"] not in scope:
            out_of_scope.append(
                OutOfScopeLink(
                    dataset_edge_id=e["edge_id"],
                    source_unit_id=e["source"],
                    source_section=s_sec,
                    target=e["target"],
                    target_doc_id=tgt["doc_id"],
                    run_id=run_id,
                )
            )
            c["references_out_of_scope"] += 1
            continue
        t_sec = to_section(units, e["target"], sections_by_doc)
        if s_sec == t_sec:
            c["references_self_loop_dropped"] += 1
            continue
        kind = tgt["unit_type"] if tgt["unit_type"] in STRUCTURAL else "block"
        g = groups.setdefault(
            (s_sec, t_sec), {"count": 0, "source_unit_ids": set(), "dataset_edge_ids": set(), "target_kind": set()}
        )
        g["count"] += 1
        g["source_unit_ids"].add(e["source"])
        g["dataset_edge_ids"].add(e["edge_id"])
        g["target_kind"].add(kind)
        c["references_kept_links"] += 1
    return groups, out_of_scope


def _lift_references(
    units: dict[str, dict], groups: dict[tuple[str, str], dict[str, Any]], run_id: str, c: Counter[str]
) -> list[Edge]:
    """One REFERENCES edge per (source section, target section) group."""
    out: list[Edge] = []
    for (s_sec, t_sec), g in groups.items():
        kinds = g["target_kind"]
        # one lifted edge can merge links to the page and to its _intro anchor; report the page-level kind first
        target_kind = next(k for k in ("document", "section", "block") if k in kinds)
        cross = units[s_sec]["doc_id"] != units[t_sec]["doc_id"]
        out.append(
            Edge(
                edge_id=edge_id("REFERENCES", s_sec, t_sec),
                edge_type="REFERENCES",
                source=s_sec,
                target=t_sec,
                cross_document=cross,
                method="dataset_link_lifted",
                run_id=run_id,
                attrs={
                    "count": g["count"],
                    "source_unit_ids": sorted(g["source_unit_ids"]),
                    "dataset_edge_ids": sorted(g["dataset_edge_ids"]),
                    "target_kind": target_kind,
                },
            )
        )
        c["references_cross_document" if cross else "references_within_document"] += 1
        c[f"references_target_kind_{target_kind}"] += 1
    return out


def validate_graph(nodes: list[Node], edges: list[Edge], masks: list[dict]) -> dict[str, Any]:
    """Checks that must hold; any failure raises in run_g1."""
    masked_ids = {m["edge_id"] for m in masks}
    by_id = {n.node_id: n for n in nodes}
    text_leaked = sorted(
        {
            m["edge_id"]
            for m in masks
            for uid in (m["source_unit_id"], *m.get("ancestor_unit_ids", []))
            if uid in by_id and remove_link(by_id[uid].text, mask_href(m))[1]
        }
    )
    ids = set(by_id)
    types = {n.node_id: n.node_type for n in nodes}
    missing = [e.edge_id for e in edges if e.source not in ids or e.target not in ids]
    parents = Counter(e.target for e in edges if e.edge_type == "CONTAINS")
    not_tree = [
        n.node_id
        for n in nodes
        if (n.node_type == "Document" and parents[n.node_id] != 0)
        or (n.node_type == "Section" and parents[n.node_id] != 1)
    ]
    leaked = [e.edge_id for e in edges if e.edge_type == "REFERENCES" and masked_ids & set(e.attrs["dataset_edge_ids"])]
    bad_ref = [
        e.edge_id
        for e in edges
        if e.edge_type == "REFERENCES" and (types[e.source] != "Section" or types[e.target] != "Section")
    ]
    return {
        "missing_endpoints": missing,
        "contains_not_tree": not_tree,
        "masked_links_leaked": leaked,
        "masked_links_in_text": text_leaked,
        "references_not_section_to_section": bad_ref,
    }


def _fingerprint(cfg: Config, inputs: dict[str, Any]) -> str:
    parts = {
        "version": G1_VERSION,
        "run_id": cfg.run_id,
        "scope": cfg.scope.model_dump(),
        "embedding": [cfg.embedding.model, cfg.embedding.revision, cfg.embedding.prefix, cfg.embedding.max_tokens],
        "inputs": inputs,
    }
    return sha256_text(repr(sorted(parts.items())))


def run_g1(cfg: Config, force: bool = False) -> dict[str, Any]:
    import json

    lay = cfg.layout
    stats_path = lay.stats("g1_structural")
    fp = _fingerprint(cfg, corpus_inputs(cfg))
    if (
        not force
        and stats_path.exists()
        and all(p.exists() for p in (lay.nodes, lay.edges_structural, lay.edges_out_of_scope))
    ):
        old = json.loads(stats_path.read_text(encoding="utf-8"))
        if old.get("fingerprint") == fp:
            old["skipped"] = "outputs already match inputs; use --force to rebuild"
            return old

    corpus = load_corpus(cfg)
    from depgraph.shared.embedding import embedding_token_count

    def needs_truncation(text: str) -> bool:
        return embedding_token_count(cfg.embedding, text) > cfg.embedding.max_tokens

    res = build_structural(corpus.units, corpus.edges, corpus.masks, corpus.scope_docs, cfg.run_id, needs_truncation)
    checks = validate_graph(res.nodes, res.edges, corpus.masks)
    if any(checks.values()):
        raise CheckFailed(f"STOP: G1 graph checks failed: { {k: len(v) for k, v in checks.items()} }")

    n_nodes = write_jsonl(lay.nodes, res.nodes, Node, "node_id")
    n_edges = write_jsonl(lay.edges_structural, res.edges, Edge, "edge_id")
    n_oos = write_jsonl(lay.edges_out_of_scope, res.out_of_scope, OutOfScopeLink, "dataset_edge_id")

    nt = Counter(n.node_type for n in res.nodes)
    et = Counter(e.edge_type for e in res.edges)
    stats = {
        **stats_header(cfg, "G1", MEASURED_DATA, fingerprint=fp),
        "scope": {**cfg.scope.model_dump(), "n_documents": len(corpus.scope_docs)},
        "files": {
            lay.rel(lay.nodes): n_nodes,
            lay.rel(lay.edges_structural): n_edges,
            lay.rel(lay.edges_out_of_scope): n_oos,
        },
        "nodes": {
            "Document": nt["Document"],
            "Section": nt["Section"],
            "sections_truncated_for_embedding": sum(n.truncated_for_embedding for n in res.nodes),
        },
        "edges": {"CONTAINS": et["CONTAINS"], "REFERENCES": et["REFERENCES"]},
        "counts": dict(sorted(res.counts.items())),
        "checks": {k: len(v) for k, v in checks.items()},
    }
    write_json(stats_path, stats)
    record_stage(cfg, "g1", {"fingerprint": fp, "files": stats["files"]})
    return stats


# ---------------------------------------------------------------- link masking
# Hide the RQ1 masked links in unit text (decision 51).
#
# kms-dataset keeps every masked link in `units.jsonl`; only `link_masks.jsonl` says which ones are hidden. Removing
# the REFERENCES edge is not enough: the link's URL is still in the text of its block, section and document, and that
# text is embedded (G2), sent to the LLM (G3/G4) and loaded into Neo4j (G5). kms-dataset's `graph.apply_masks` says
# experiments must build their graph from the masked view; this module does the same, with the same rule
# (`graph._remove_link`): the markdown or HTML link is replaced by its anchor text.


def remove_link(text: str, href: str) -> tuple[str, int]:
    """Replace every markdown `[anchor](href "title")` and HTML `<a href="href">anchor</a>` link to `href` with its
    anchor text. Returns the new text and how many links were removed."""
    h = re.escape(href)
    n = 0

    def anchor(m: re.Match[str]) -> str:
        nonlocal n
        n += 1
        return m.group(1)

    text = re.sub(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*" + h + r"(?:\s+\"[^\"]*\")?\s*\)", anchor, text)
    text = re.sub(r"<a\s[^>]*?href\s*=\s*[\"']" + h + r"[\"'][^>]*>(.*?)</a>", anchor, text, flags=re.I | re.S)
    return text, n


def mask_href(mask: Mapping[str, Any]) -> str:
    """The href as it appears in unit text (`{{< ref "x" >}}` is rendered to `x`, so masks carry `rendered_href`)."""
    return str(mask.get("rendered_href") or mask["raw_link"])


def ancestors(units: Mapping[str, Mapping[str, Any]], unit_id: str) -> list[str]:
    out: list[str] = []
    cur = units[unit_id].get("parent_id")
    while cur is not None:
        if cur in out:
            raise ValueError(f"parent cycle at {cur}")
        out.append(cur)
        cur = units[cur].get("parent_id")
    return out


def masked_texts(
    units: Mapping[str, Mapping[str, Any]], masks: list[Mapping[str, Any]]
) -> tuple[dict[str, str], dict[str, int]]:
    """Text of every unit touched by a mask, with the masked links removed from the source unit and all its ancestors.

    Returns ({unit_id: masked text} for changed units only, counts). `masks_source_not_found` counts masks whose
    source unit is not in `units`; `masks_link_not_found` counts masks whose link was not found in the source
    unit's text (both should be 0 on kms-dataset v0.2)."""
    texts: dict[str, str] = {}
    c = {"masks_applied": 0, "masks_source_not_found": 0, "masks_link_not_found": 0}
    for m in sorted(masks, key=lambda m: str(m["edge_id"])):
        src = m["source_unit_id"]
        if src not in units:
            c["masks_source_not_found"] += 1
            continue
        href = mask_href(m)
        found_in_source = False
        for uid in [src, *ancestors(units, src)]:
            new, n = remove_link(texts.get(uid, units[uid]["text"]), href)
            if n:
                texts[uid] = new
                found_in_source = found_in_source or uid == src
        c["masks_applied" if found_in_source else "masks_link_not_found"] += 1
    return texts, c

"""G1: structural nodes and edges.

Inputs: this run's corpus (output/<run_id>/corpus/units.jsonl, edges.jsonl, written by g0) and the optional
holdout file (`dataset.holdout`, kms-dataset link_masks.jsonl format).
Outputs (output/<run_id>/): nodes.jsonl, edges_structural.jsonl, edges_out_of_scope.jsonl, stats/g1_structural.json,
and (when `passage.enabled`) passages.jsonl, edges_passage.jsonl, and (when the dataset has a versions file,
`dataset.versions`) versions.jsonl, edges_version.jsonl.

- Nodes: units of type document and section whose doc is in scope. Masked links are removed from their text
  first (the link becomes its anchor text, in the source unit and every ancestor; decision 51), so the hidden
  URL reaches neither the embeddings, the LLM nor Neo4j. `content_hash` is recomputed for changed text. Token
  counts come from the embedding tokenizer on that masked text (decision 86): `n_tokens` the text alone,
  `n_tokens_embed` (Sections) what G2 encodes, prefix and special tokens included.
- CONTAINS: dataset edges document -> section and section -> section only.
- REFERENCES: masked links removed first (by dataset edge_id); source and target lifted to the enclosing
  section; a link to a whole page points at the page's `_intro` section (first section by order if none);
  duplicates merged with `count`. Links to pages outside the scope go to edges_out_of_scope.jsonl.
- Passages (docs/passage_plan.md): each section's own blocks, masked text, packed by `shared/passages.py`.
  CONTAINS Section -> Passage and NEXT_PASSAGE go to edges_passage.jsonl, so nodes.jsonl and
  edges_structural.jsonl (and the fingerprints of G2-G4) do not change.
- Versions (decision 77): the dataset's version records of the in-scope documents become Version nodes, with
  HAS_VERSION and SUPERSEDES in edges_version.jsonl (`shared/versions.py`); the same reason keeps them apart.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from depgraph.core.config import Config, PassageConfig
from depgraph.core.errors import CheckFailed
from depgraph.shared.common import MEASURED_DATA, quantiles, record_stage, stats_header
from depgraph.shared.files import sha256_by_name, sha256_text, write_json, write_jsonl
from depgraph.shared.ingest.corpus import corpus_inputs, load_corpus, read_manifest, wrong_g1_files
from depgraph.shared.passages import PASSAGE_VERSION, build_passages, coverage_ok, passage_edges
from depgraph.shared.schemas import Edge, Node, OutOfScopeLink, Passage, Version, edge_id
from depgraph.shared.versions import (
    build_versions,
    load_version_records,
    validate_versions,
    version_edges,
    version_stats,
)

# bump when the logic changes; part of the resume fingerprint
# (v2: masked links out of text; v3: Passage nodes; v4: Document nodes without text; v5: passage masking and
# coverage fixes; v6: sibling links of masked URLs dropped, passage-v2; v7: Version nodes)
G1_VERSION = "g1-v8"  # v8: n_tokens / n_tokens_embed from the embedding tokenizer (#86)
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
    count_tokens: Callable[[str], int],
    count_embed: Callable[[str], int],
    max_tokens: int,
) -> G1Result:
    """`count_tokens`: tokens of a text alone; `count_embed`: tokens the embedding model sees for it; a Section over
    `max_tokens` is flagged `truncated_for_embedding`."""
    scope = set(scope_docs)
    masked_ids = {m["edge_id"] for m in masks}
    c: Counter[str] = Counter()
    sections_by_doc: dict[str, list[dict]] = defaultdict(list)
    for u in units.values():
        if u["unit_type"] == "section":
            sections_by_doc[u["doc_id"]].append(u)

    nodes = _build_nodes(units, masks, scope, run_id, count_tokens, count_embed, max_tokens, c)
    node_ids = {n.node_id for n in nodes}
    out_edges = _build_contains(units, edges, node_ids, run_id, c)
    siblings = masked_sibling_edge_ids(units, edges, masks) - masked_ids
    groups, out_of_scope = _group_references(units, edges, scope, masked_ids, siblings, sections_by_doc, run_id, c)
    out_edges += _lift_references(units, groups, run_id, c)
    c["masks_total_in_dataset"] = len(masked_ids)
    return G1Result(nodes=nodes, edges=out_edges, out_of_scope=out_of_scope, counts=dict(c))


def _build_nodes(
    units: dict[str, dict],
    masks: list[dict],
    scope: set[str],
    run_id: str,
    count_tokens: Callable[[str], int],
    count_embed: Callable[[str], int],
    max_tokens: int,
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
        is_section = u["unit_type"] == "section"
        n_embed = count_embed(text) if is_section else None
        nodes.append(
            Node(
                node_id=u["unit_id"],
                node_type="Document" if u["unit_type"] == "document" else "Section",
                doc_id=u["doc_id"],
                heading_path=u["heading_path"],
                order=u["order"],
                text=None if u["unit_type"] == "document" else text,  # decision 73: no page text
                content_hash=sha256_text(text) if changed else u["content_hash"],
                n_tokens=count_tokens(text),
                n_tokens_embed=n_embed,
                truncated_for_embedding=n_embed is not None and n_embed > max_tokens,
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
    siblings: set[str],
    sections_by_doc: dict[str, list[dict]],
    run_id: str,
    c: Counter[str],
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[OutOfScopeLink]]:
    """Dataset REFERENCES links from in-scope sources, lifted to (source section, target section) groups.

    Masked links are dropped, and so are their unmasked siblings (`masked_sibling_edge_ids`); links into documents
    outside the scope are returned as OutOfScopeLink, and links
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
        if e["edge_id"] in siblings:
            c["references_masked_sibling_removed"] += 1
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


def section_blocks(
    units: Mapping[str, Mapping[str, Any]], section_ids: set[str], masked: Mapping[str, str]
) -> dict[str, list[dict[str, Any]]]:
    """Each section's own child blocks (not its subsections), with the masked text where a mask changed it."""
    out: dict[str, list[dict[str, Any]]] = {sid: [] for sid in section_ids}
    for u in units.values():
        if u["unit_type"] in STRUCTURAL or u.get("parent_id") not in section_ids:
            continue
        out[u["parent_id"]].append({**u, "text": masked.get(u["unit_id"], u["text"])})
    return out


def masked_hrefs_by_section(
    units: Mapping[str, Mapping[str, Any]],
    masks: Sequence[Mapping[str, Any]],
    key: Callable[[Mapping[str, Any]], str] | None = None,
) -> dict[str, set[str]]:
    """{ancestor unit_id: hrefs (or `key`) of masks under it}. `masked_texts` removes every copy of a masked href
    from the source's ancestors, so a sibling block that links the same URL loses that link in its Section's text."""
    out: dict[str, set[str]] = defaultdict(set)
    for m in masks:
        if m["source_unit_id"] in units:
            for a in ancestors(units, m["source_unit_id"]):
                out[a].add((key or mask_href)(m))
    return out


def masked_sibling_edge_ids(
    units: Mapping[str, Mapping[str, Any]], edges: Sequence[Mapping[str, Any]], masks: Sequence[Mapping[str, Any]]
) -> set[str]:
    """Dataset REFERENCES edges that link a masked URL from a block of one of the mask source's ancestor sections
    (or from such a section itself). Their Section text has lost the link, and keeping the edge would put the
    held-out (source section, target section) pair back into the graph."""
    by_section = masked_hrefs_by_section(units, masks, key=lambda m: str(m["raw_link"]))
    out: set[str] = set()
    for e in edges:
        u = units.get(e["source"])
        if e["edge_type"] != "REFERENCES" or u is None:
            continue
        holder = e["source"] if u["unit_type"] in STRUCTURAL else u.get("parent_id") or ""
        if (e.get("evidence") or {}).get("raw_link") in by_section.get(holder, ()):
            out.add(e["edge_id"])
    return out


def passage_block_texts(units: Mapping[str, Mapping[str, Any]], masks: list[Mapping[str, Any]]) -> dict[str, str]:
    """Masked text of every changed block: the source block's link is removed (`masked_texts`), and so is every
    other copy of that href in blocks of the source's ancestor sections, so Passages match their Section's text."""
    texts, _ = masked_texts(units, masks)
    hrefs = masked_hrefs_by_section(units, masks)
    out = {uid: t for uid, t in texts.items() if units[uid]["unit_type"] not in STRUCTURAL}
    for u in units.values():
        hs = hrefs.get(u.get("parent_id") or "")
        if not hs or u["unit_type"] in STRUCTURAL:
            continue
        text, removed = out.get(u["unit_id"], u["text"]), 0
        for h in sorted(hs):
            text, n = remove_link(text, h)
            removed += n
        if removed:
            out[u["unit_id"]] = text
    return out


def build_passage_layer(
    units: dict[str, dict],
    nodes: list[Node],
    masks: list[dict],
    count_embed: Callable[[str], int],
    count_tokens: Callable[[str], int],
    offsets: Callable[[str], list[tuple[int, int]]],
    pcfg: PassageConfig,
    max_tokens: int,
    run_id: str,
) -> tuple[list[Passage], list[Edge]]:
    """Passage nodes of every Section node, from its own child blocks with masked links removed (decision 51)."""
    scope = {n.doc_id for n in nodes}
    masked = passage_block_texts(units, [m for m in masks if units.get(m["source_unit_id"], {}).get("doc_id") in scope])
    sections = [n for n in nodes if n.node_type == "Section"]
    blocks = section_blocks(units, {n.node_id for n in sections}, masked)
    passages: list[Passage] = []
    for n in sections:
        sec = {"node_id": n.node_id, "doc_id": n.doc_id, "heading_path": n.heading_path}
        passages += build_passages(sec, blocks[n.node_id], count_embed, count_tokens, offsets, pcfg, max_tokens, run_id)
    return passages, passage_edges(passages, run_id)


def validate_passages(
    units: Mapping[str, Mapping[str, Any]],
    nodes: list[Node],
    passages: list[Passage],
    edges: list[Edge],
    masks: list[dict],
    max_tokens: int,
) -> dict[str, list[str]]:
    """Checks on the Passage layer that must hold; any failure raises in run_g1."""
    sections = {n.node_id: n for n in nodes if n.node_type == "Section"}
    by_id = {p.node_id: p for p in passages}
    contains_in: dict[str, list[str]] = defaultdict(list)
    next_out: Counter[str] = Counter()
    next_in: Counter[str] = Counter()
    bad_edges: list[str] = []
    for e in edges:
        if e.edge_type == "CONTAINS":
            contains_in[e.target].append(e.source)
            if e.target not in by_id or e.source not in sections:
                bad_edges.append(e.edge_id)
        elif e.edge_type == "NEXT_PASSAGE":
            a, b = by_id.get(e.source), by_id.get(e.target)
            next_out[e.source] += 1
            next_in[e.target] += 1
            if a is None or b is None or a.parent_id != b.parent_id or b.order != a.order + 1:
                bad_edges.append(e.edge_id)
        else:
            bad_edges.append(e.edge_id)
    per_section: dict[str, list[Passage]] = defaultdict(list)
    for p in passages:
        per_section[p.parent_id].append(p)
    not_one_parent = [p.node_id for p in passages if contains_in[p.node_id] != [p.parent_id]]
    not_chain = [
        sid
        for sid, ps in per_section.items()
        if sum(next_out[p.node_id] for p in ps) != len(ps) - 1
        or any(next_out[p.node_id] > 1 or next_in[p.node_id] > 1 for p in ps)
        or sorted(p.order for p in ps) != list(range(1, len(ps) + 1))
    ]
    uses: Counter[str] = Counter(uid for p in passages for uid in p.unit_ids)
    split_ids = {uid for p in passages if p.split_block for uid in p.unit_ids}
    blocks = section_blocks(units, set(sections), {})
    block_not_once = sorted(
        b["unit_id"]
        for bs in blocks.values()
        for b in bs
        if uses[b["unit_id"]] == 0 or (uses[b["unit_id"]] > 1 and b["unit_id"] not in split_ids)
    )
    not_covered = [
        sid
        for sid, n in sections.items()
        # a section with no blocks has no passages; its text is only a heading (an `_index.md` _intro gets the
        # page title from ingest), so there is no body to cover
        if (
            per_section.get(sid)
            if not blocks[sid]
            else not coverage_ok(
                n.text or "",
                int(units[sid].get("heading_level") or 0),
                per_section.get(sid, []),
                first_block=str(min(blocks[sid], key=lambda b: (b["order"], b["unit_id"]))["text"]),
            )
        )
    ]
    over_max = [p.node_id for p in passages if p.n_tokens_embed > max_tokens]
    under = {
        m["edge_id"]: {m["source_unit_id"], *ancestors(units, m["source_unit_id"])}
        for m in masks
        if m["source_unit_id"] in units
    }
    text_leaked = sorted(
        {
            m["edge_id"]
            for m in masks
            for p in passages
            # passages of the source block or of its ancestor sections: their Section text lost every copy of
            # the URL; passages elsewhere may keep an unmasked link to the same URL
            if (p.parent_id in under.get(m["edge_id"], ()) or m["source_unit_id"] in p.unit_ids)
            and remove_link(p.text, mask_href(m))[1]
        }
    )
    return {
        "passage_edges_invalid": bad_edges,
        "passages_without_one_section_parent": not_one_parent,
        "next_passage_not_one_chain_per_section": not_chain,
        "blocks_not_in_one_passage": block_not_once,
        "sections_text_not_covered_by_passages": not_covered,
        "passages_over_max_tokens": over_max,
        "masked_links_in_passage_text": text_leaked,
    }


def passage_stats(passages: list[Passage], edges: list[Edge], n_sections: int) -> dict[str, Any]:
    """The Passage layer's counts for stats/g1_structural.json."""
    per_section = Counter(p.parent_id for p in passages)
    emb = quantiles([p.n_tokens_embed for p in passages])
    uses = Counter(uid for p in passages for uid in p.unit_ids)
    et = Counter(e.edge_type for e in edges)
    return {
        "passages": len(passages),
        "sections_without_passage": n_sections - len(per_section),
        "per_section": {
            "median": statistics.median(per_section.values()) if per_section else 0,
            "max": max(per_section.values(), default=0),
        },
        "n_tokens_embed": {
            k: emb.get(q, 0) for k, q in (("min", "min"), ("median", "p50"), ("p90", "p90"), ("max", "max"))
        },
        "passages_with_split_block": sum(p.split_block for p in passages),
        "blocks_split": sum(1 for n in uses.values() if n > 1),
        "edges": {"CONTAINS_section_passage": et["CONTAINS"], "NEXT_PASSAGE": et["NEXT_PASSAGE"]},
    }


def validate_graph(
    units: Mapping[str, Mapping[str, Any]], nodes: list[Node], edges: list[Edge], masks: list[dict]
) -> dict[str, Any]:
    """Checks that must hold; any failure raises in run_g1."""
    masked_ids = {m["edge_id"] for m in masks}
    by_id = {n.node_id: n for n in nodes}
    text_leaked = sorted(
        {
            m["edge_id"]
            for m in masks
            if m["source_unit_id"] in units
            # the units masking walked (masked_texts), not the holdout's optional ancestor_unit_ids
            for uid in (m["source_unit_id"], *ancestors(units, m["source_unit_id"]))
            if uid in by_id and remove_link(by_id[uid].text or "", mask_href(m))[1]
        }
    )
    # a link form remove_link cannot match (e.g. `[a](u 'T')`, `[a](<u>)`, reference-style) would stay in the text
    # unnoticed, because text_leaked looks for it with the same regex
    not_matched = sorted(
        m["edge_id"]
        for m in masks
        if m["source_unit_id"] in units and not remove_link(units[m["source_unit_id"]]["text"], mask_href(m))[1]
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
        "masked_links_not_matched": not_matched,
        "references_not_section_to_section": bad_ref,
    }


def _fingerprint(cfg: Config, inputs: dict[str, Any]) -> str:
    parts = {
        "version": G1_VERSION,
        "run_id": cfg.run_id,
        "scope": cfg.scope.model_dump(),
        "embedding": [cfg.embedding.model, cfg.embedding.revision, cfg.embedding.prefix, cfg.embedding.max_tokens],
        "passage": [PASSAGE_VERSION, cfg.passage.model_dump(), cfg.passage_max_tokens],
        "inputs": inputs,
    }
    return sha256_text(repr(sorted(parts.items())))


def run_g1(cfg: Config, force: bool = False) -> dict[str, Any]:
    import json

    lay = cfg.layout
    stats_path = lay.stats("g1_structural")
    inputs = corpus_inputs(cfg)
    fp = _fingerprint(cfg, inputs)
    outputs = [lay.nodes, lay.edges_structural, lay.edges_out_of_scope]
    if cfg.passage.enabled:
        outputs += [lay.passages, lay.edges_passage]
    records = load_version_records(cfg.dataset.versions)
    if records:
        outputs += [lay.versions, lay.edges_version]
    if not force and stats_path.exists() and all(p.exists() for p in outputs):
        old = json.loads(stats_path.read_text(encoding="utf-8"))
        if old.get("fingerprint") == fp and not wrong_g1_files(cfg):  # a cut or changed file is built again
            old["skipped"] = "outputs already match inputs; use --force to rebuild"
            return old

    corpus = load_corpus(cfg)
    from depgraph.shared.embedding import embedding_token_count, embedding_token_offsets

    def count_tokens(text: str) -> int:
        return embedding_token_count(cfg.embedding, text, raw=True)

    def count_embed(text: str) -> int:
        return embedding_token_count(cfg.embedding, text)

    res = build_structural(
        corpus.units,
        corpus.edges,
        corpus.masks,
        corpus.scope_docs,
        cfg.run_id,
        count_tokens,
        count_embed,
        cfg.embedding.max_tokens,
    )
    checks = validate_graph(corpus.units, res.nodes, res.edges, corpus.masks)
    passages: list[Passage] = []
    p_edges: list[Edge] = []
    if cfg.passage.enabled:
        passages, p_edges = build_passage_layer(
            corpus.units,
            res.nodes,
            corpus.masks,
            count_embed,
            count_tokens,
            lambda text: embedding_token_offsets(cfg.embedding, text),
            cfg.passage,
            cfg.passage_max_tokens,
            cfg.run_id,
        )
        checks |= validate_passages(corpus.units, res.nodes, passages, p_edges, corpus.masks, cfg.passage_max_tokens)
    versions: list[Version] = []
    v_edges: list[Edge] = []
    if records:
        documents = {n.doc_id: n for n in res.nodes if n.node_type == "Document"}
        versions = build_versions(records, documents, cfg.run_id)
        v_edges = version_edges(versions, cfg.run_id)
        manifest = read_manifest(cfg)
        checks |= validate_versions(
            versions, v_edges, documents, manifest["inputs"], manifest["dataset"]["spec"]["id_prefix"]
        )
    if any(checks.values()):
        raise CheckFailed(f"STOP: G1 graph checks failed: { {k: len(v) for k, v in checks.items()} }")

    n_nodes = write_jsonl(lay.nodes, res.nodes, Node, "node_id")
    n_edges = write_jsonl(lay.edges_structural, res.edges, Edge, "edge_id")
    n_oos = write_jsonl(lay.edges_out_of_scope, res.out_of_scope, OutOfScopeLink, "dataset_edge_id")
    files = {
        lay.rel(lay.nodes): n_nodes,
        lay.rel(lay.edges_structural): n_edges,
        lay.rel(lay.edges_out_of_scope): n_oos,
    }
    if cfg.passage.enabled:
        files[lay.rel(lay.passages)] = write_jsonl(lay.passages, passages, Passage, "node_id")
        files[lay.rel(lay.edges_passage)] = write_jsonl(lay.edges_passage, p_edges, Edge, "edge_id")
    else:  # files of an earlier run with passages on would otherwise be loaded by G5
        lay.passages.unlink(missing_ok=True)
        lay.edges_passage.unlink(missing_ok=True)
    if records:
        files[lay.rel(lay.versions)] = write_jsonl(lay.versions, versions, Version, "node_id")
        files[lay.rel(lay.edges_version)] = write_jsonl(lay.edges_version, v_edges, Edge, "edge_id")
    else:  # likewise for an earlier run whose dataset had a versions file
        lay.versions.unlink(missing_ok=True)
        lay.edges_version.unlink(missing_ok=True)

    nt = Counter(n.node_type for n in res.nodes)
    et = Counter(e.edge_type for e in res.edges)
    stats = {
        **stats_header(cfg, "G1", MEASURED_DATA, fingerprint=fp),
        "scope": {**cfg.scope.model_dump(), "n_documents": len(corpus.scope_docs)},
        "files": files,
        "inputs": inputs,
        "outputs_sha256": sha256_by_name(lay.root, [lay.root / name for name in files]),
        "nodes": {
            "Document": nt["Document"],
            "Section": nt["Section"],
            "sections_truncated_for_embedding": sum(n.truncated_for_embedding for n in res.nodes),
        },
        "edges": {"CONTAINS": et["CONTAINS"], "REFERENCES": et["REFERENCES"]},  # edges_structural.jsonl only
        "passage": (
            {
                "version": PASSAGE_VERSION,
                "config": {**cfg.passage.model_dump(), "max_tokens_resolved": cfg.passage_max_tokens},
                **passage_stats(passages, p_edges, nt["Section"]),
            }
            if cfg.passage.enabled
            else {"enabled": False}
        ),
        "version": version_stats(versions, v_edges) if records else {"enabled": False},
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

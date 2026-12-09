import { describe, expect, it } from "vitest";
import type { GraphEdge, GraphNode } from "../api/types";
import { countBy, emptyGraph, mergeGraph, removeNodes } from "./merge";

const node = (id: string, label = "Section"): GraphNode => ({
  id,
  label,
  doc_id: "d",
  title: id,
  heading_path: [id],
  order: 0,
  n_tokens: 1,
  preview: "",
});
const edge = (id: string, source: string, target: string, type = "RELATED"): GraphEdge => ({
  id,
  type,
  source,
  target,
  props: {},
});

describe("mergeGraph", () => {
  it("adds nodes and edges once, keeping the first copy", () => {
    const a = mergeGraph(emptyGraph(), { nodes: [node("a"), node("b")], edges: [edge("e1", "a", "b")] });
    expect(a.addedNodes).toEqual(["a", "b"]);
    const b = mergeGraph(a.graph, { nodes: [{ ...node("a"), title: "changed" }, node("c")], edges: [edge("e1", "a", "b")] });
    expect(b.addedNodes).toEqual(["c"]);
    expect(b.addedEdges).toEqual([]);
    expect(b.graph.nodes.get("a")?.title).toBe("a");
  });

  it("drops edges whose endpoints are missing", () => {
    const r = mergeGraph(emptyGraph(), { nodes: [node("a")], edges: [edge("e1", "a", "zzz")] });
    expect(r.graph.edges.size).toBe(0);
  });

  it("returns the same object when nothing changes", () => {
    const g = mergeGraph(emptyGraph(), { nodes: [node("a")], edges: [] }).graph;
    expect(mergeGraph(g, { nodes: [node("a")], edges: [] }).graph).toBe(g);
  });
});

describe("removeNodes / countBy", () => {
  it("removes a node with its edges and counts what is left", () => {
    const g = mergeGraph(emptyGraph(), {
      nodes: [node("d", "Document"), node("a"), node("b")],
      edges: [edge("c1", "d", "a", "CONTAINS"), edge("r1", "a", "b")],
    }).graph;
    const left = removeNodes(g, ["a"]);
    expect([...left.nodes.keys()]).toEqual(["d", "b"]);
    expect(left.edges.size).toBe(0);
    expect(countBy(g)).toEqual({ labels: { Document: 1, Section: 2 }, types: { CONTAINS: 1, RELATED: 1 } });
    expect(removeNodes(g, ["nope"])).toBe(g);
  });
});

describe("passages", () => {
  it("counts Passage nodes and NEXT_PASSAGE edges apart, and drops them with their section", () => {
    const g = mergeGraph(emptyGraph(), {
      nodes: [node("s"), node("s#psg1", "Passage"), node("s#psg2", "Passage")],
      edges: [
        edge("c1", "s", "s#psg1", "CONTAINS"),
        edge("c2", "s", "s#psg2", "CONTAINS"),
        edge("n1", "s#psg1", "s#psg2", "NEXT_PASSAGE"),
      ],
    }).graph;
    expect(countBy(g)).toEqual({ labels: { Section: 1, Passage: 2 }, types: { CONTAINS: 2, NEXT_PASSAGE: 1 } });
    const left = removeNodes(g, ["s#psg1"]);
    expect([...left.edges.keys()]).toEqual(["c2"]);
  });
});

describe("versions", () => {
  it("counts Version nodes with HAS_VERSION and SUPERSEDES apart from the document's sections", () => {
    const g = mergeGraph(emptyGraph(), {
      nodes: [node("d", "Document"), node("d@v0001", "Version"), node("d@v0002", "Version")],
      edges: [
        edge("h1", "d", "d@v0001", "HAS_VERSION"),
        edge("h2", "d", "d@v0002", "HAS_VERSION"),
        edge("s1", "d@v0002", "d@v0001", "SUPERSEDES"),
      ],
    }).graph;
    expect(countBy(g)).toEqual({ labels: { Document: 1, Version: 2 }, types: { HAS_VERSION: 2, SUPERSEDES: 1 } });
    expect([...removeNodes(g, ["d@v0001"]).edges.keys()]).toEqual(["h2"]);
  });
});

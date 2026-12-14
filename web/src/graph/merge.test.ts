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
    expect([...removeNodes(g, ["b"]).edges.keys()]).toEqual(["c1"]); // edges not touching it stay
    expect(countBy(g)).toEqual({ labels: { Document: 1, Section: 2 }, types: { CONTAINS: 1, RELATED: 1 } });
    expect(removeNodes(g, ["nope"])).toBe(g);
  });
});

import { describe, expect, it } from "vitest";
import type { GraphEdge, GraphNode } from "../api/types";
import { ancestorsOf, computeView, nearestVisible, parentsOf } from "./collapse";
import { emptyGraph, mergeGraph } from "./merge";

const node = (id: string, label: string): GraphNode => ({
  id, label, doc_id: null, title: id, heading_path: [], order: 0, n_tokens: 1, preview: "",
});
const edge = (id: string, type: string, source: string, target: string): GraphEdge => ({ id, type, source, target, props: {} });

// d1 > s1 > p1, d1 > s2; d2 > s3
const { graph } = mergeGraph(emptyGraph(), {
  nodes: [node("d1", "Document"), node("d2", "Document"), node("s1", "Section"), node("s2", "Section"), node("s3", "Section"), node("p1", "Passage")],
  edges: [
    edge("c1", "CONTAINS", "d1", "s1"), edge("c2", "CONTAINS", "d1", "s2"), edge("c3", "CONTAINS", "d2", "s3"), edge("c4", "CONTAINS", "s1", "p1"),
    edge("r1", "RELATED", "s1", "s3"), edge("r2", "RELATED", "s3", "s2"), edge("r3", "RELATED", "s1", "s2"), edge("x1", "DEPENDS", "s3", "s1"),
  ],
});
const parents = parentsOf(graph);
const none = new Set<string>();
const view = (collapsed: string[], labels: string[] = [], types: string[] = []) =>
  computeView(graph, parents, new Set(collapsed), new Set(labels), new Set(types));

describe("computeView", () => {
  it("draws every node and relationship when nothing is filtered or collapsed", () => {
    const v = view([]);
    expect([v.visible.nodes.size, v.visible.edges.size, v.meta.size]).toEqual([6, 8, 0]);
  });

  it("folds a cluster and accounts for every relationship that leaves it", () => {
    const v = view(["d1"]);
    expect([...v.visible.nodes.keys()]).toEqual(["d1", "d2", "s3"]);
    expect(v.foldedCount.get("d1")).toBe(3);
    // the two RELATED lines have opposite directions in the data but no direction on screen: one line
    expect([...v.meta.values()].map((m) => [m.type, m.source, m.target, m.edges])).toEqual([
      ["RELATED", "d1", "s3", ["r1", "r2"]],
      ["DEPENDS", "s3", "d1", ["x1"]],
    ]);
  });

  it("uses the outermost collapsed ancestor, and joins two collapsed clusters", () => {
    const v = view(["s1", "d1", "d2"]);
    expect(v.foldedInto.get("p1")).toBe("d1");
    expect([...v.meta.values()].map((m) => [m.source, m.target])).toEqual([["d1", "d2"], ["d2", "d1"]]);
  });

  it("keeps filters in force: no line for a hidden type, no count for a hidden label, no fold into a hidden node", () => {
    expect([...view(["d1"], [], ["RELATED"]).meta.values()].map((m) => m.type)).toEqual(["DEPENDS"]);
    expect(view(["d1"], ["Passage"]).foldedCount.get("d1")).toBe(2);
    expect(view(["d1"], ["Document"]).visible.nodes.has("s1")).toBe(true);
  });
});

it("falls back to the nearest drawn ancestor", () => {
  expect(nearestVisible("p1", parents, view([], ["Passage"]))).toBe("s1");
  expect(nearestVisible("p1", parents, view(["d1"]))).toBe("d1");
  expect(nearestVisible("s1", parents, view([], ["Section", "Document"]))).toBeNull();
});

it("ends on a cycle", () => {
  expect(ancestorsOf("a", new Map([["a", "b"], ["b", "a"]]))).toEqual(["b"]);
  expect(computeView(graph, parents, none, none, none).visible.nodes.size).toBe(6);
});

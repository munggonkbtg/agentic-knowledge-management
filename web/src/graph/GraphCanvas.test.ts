import cytoscape from "cytoscape";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { GraphEdge, GraphNode } from "../api/types";
import { computeView, parentsOf } from "./collapse";
import { applyView, layoutAll, settle } from "./GraphCanvas";
import { emptyGraph, mergeGraph } from "./merge";

beforeEach(() => vi.stubGlobal("window", { matchMedia: () => ({ matches: true }) })); // reduced motion: no animation
afterEach(() => vi.unstubAllGlobals());

const node = (id: string, label: string): GraphNode => ({
  id, label, doc_id: null, title: id, heading_path: [], order: 0, n_tokens: 1, preview: "",
});
const contains = (source: string, target: string): GraphEdge => ({ id: `${source}>${target}`, type: "CONTAINS", source, target, props: {} });

/** A headless canvas (no browser) with the real view and placement code. */
function canvas(nodes: GraphNode[], edges: GraphEdge[]) {
  const { graph } = mergeGraph(emptyGraph(), { nodes, edges });
  const cy = cytoscape({
    headless: true,
    styleEnabled: true,
    style: [{ selector: ".hidden", style: { display: "none" } }],
    elements: [
      ...nodes.map((n) => ({ data: { id: n.id, label: n.label } })),
      ...edges.map((e) => ({ data: { id: e.id, source: e.source, target: e.target, type: e.type } })),
    ],
  });
  const show = (collapsed: string[], hiddenLabels: string[] = []) =>
    applyView(cy, computeView(graph, parentsOf(graph), new Set(collapsed), new Set(hiddenLabels), new Set()), graph.nodes);
  const at = (id: string) => ({ ...cy.getElementById(id).position() });
  return { cy, show, at };
}

// the server sends passages before sections, so p comes before s here too
const small = () => canvas([node("d", "Document"), node("p", "Passage"), node("s", "Section")], [contains("d", "s"), contains("s", "p")]);

it("moves a whole cluster with its collapsed document, also when a section in it was collapsed first", () => {
  const { cy, show, at } = small();
  cy.getElementById("d").position({ x: 0, y: 0 });
  cy.getElementById("s").position({ x: 100, y: 0 });
  cy.getElementById("p").position({ x: 100, y: 50 });
  show(["s"]);
  show(["s", "d"]);
  cy.getElementById("d").position({ x: 1000, y: 500 });
  show(["s"]);
  show([]);
  expect([at("s"), at("p")]).toEqual([{ x: 1100, y: 500 }, { x: 1100, y: 550 }]);
});

it("places a filtered node again when the layout changed while it was hidden", () => {
  const { cy, show, at } = small();
  show([]);
  settle(cy, "grid");
  show([], ["Passage"]);
  layoutAll(cy, "grid", false);
  cy.getElementById("p").position({ x: 1e6, y: 1e6 }); // its old place, far from where the graph is now
  show([]);
  settle(cy, "grid");
  expect(Math.abs(at("p").x)).toBeLessThan(1e5);
});

it("does not move a large graph when a few nodes join it", () => {
  const sections = Array.from({ length: 900 }, (_, i) => node(`s${i}`, "Section"));
  const extra = Array.from({ length: 50 }, (_, i) => node(`p${i}`, "Passage"));
  const { cy, show, at } = canvas([...sections, ...extra], extra.map((p) => contains("s7", p.id)));
  show([], ["Passage"]);
  layoutAll(cy, "grid", false);
  const before = sections.map((s) => at(s.id));
  show([]);
  settle(cy, "force");
  expect(sections.map((s) => at(s.id))).toEqual(before);
  const spots = extra.map((p) => at(p.id));
  const apart = spots.flatMap((a, i) => spots.slice(i + 1).map((b) => Math.hypot(a.x - b.x, a.y - b.y)));
  expect(Math.min(...apart)).toBeGreaterThan(10); // a passage is 10 wide: none covers another
});

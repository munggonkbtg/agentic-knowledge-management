import type { GraphEdge, GraphNode, GraphPayload } from "../api/types";

/** The elements on screen. Maps keep insertion order, so the canvas adds elements in a stable order. */
export interface GraphState {
  nodes: ReadonlyMap<string, GraphNode>;
  edges: ReadonlyMap<string, GraphEdge>;
}

export const emptyGraph = (): GraphState => ({ nodes: new Map(), edges: new Map() });

export interface MergeResult {
  graph: GraphState;
  addedNodes: string[];
  addedEdges: string[];
}

/** Add a payload to the graph: nodes and edges are deduplicated by id (existing ones are kept), and an edge whose
 * endpoint is in neither the graph nor the payload is dropped, since the canvas cannot draw it. Returns the same
 * `graph` object when nothing changed. */
export function mergeGraph(graph: GraphState, payload: Pick<GraphPayload, "nodes" | "edges">): MergeResult {
  const nodes = new Map(graph.nodes);
  const edges = new Map(graph.edges);
  const addedNodes: string[] = [];
  const addedEdges: string[] = [];
  for (const n of payload.nodes) {
    if (!nodes.has(n.id)) {
      nodes.set(n.id, n);
      addedNodes.push(n.id);
    }
  }
  for (const e of payload.edges) {
    if (edges.has(e.id) || !nodes.has(e.source) || !nodes.has(e.target)) continue;
    edges.set(e.id, e);
    addedEdges.push(e.id);
  }
  if (addedNodes.length === 0 && addedEdges.length === 0) return { graph, addedNodes, addedEdges };
  return { graph: { nodes, edges }, addedNodes, addedEdges };
}

/** Remove nodes and every edge that touches them. */
export function removeNodes(graph: GraphState, ids: Iterable<string>): GraphState {
  const drop = new Set(ids);
  if (![...drop].some((id) => graph.nodes.has(id))) return graph;
  const nodes = new Map([...graph.nodes].filter(([id]) => !drop.has(id)));
  const edges = new Map([...graph.edges].filter(([, e]) => !drop.has(e.source) && !drop.has(e.target)));
  return { nodes, edges };
}

/** Counts per label and per type of what is on screen. */
export function countBy(graph: GraphState): { labels: Record<string, number>; types: Record<string, number> } {
  const labels: Record<string, number> = {};
  const types: Record<string, number> = {};
  graph.nodes.forEach((n) => (labels[n.label] = (labels[n.label] ?? 0) + 1));
  graph.edges.forEach((e) => (types[e.type] = (types[e.type] ?? 0) + 1));
  return { labels, types };
}

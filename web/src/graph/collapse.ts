import type { GraphState } from "./merge";
import { UNDIRECTED_TYPES } from "./style";

/** Relationships of folded nodes, drawn as one line between the nodes that stand for them. */
export interface MetaEdge {
  id: string;
  type: string;
  source: string;
  target: string;
  edges: string[]; // ids of the real relationships behind it
}

/** What the canvas draws, after the filters and the collapsed clusters. */
export interface GraphView {
  visible: GraphState;
  foldedInto: ReadonlyMap<string, string>; // folded node -> the collapsed node that stands for it
  foldedCount: ReadonlyMap<string, number>; // collapsed node -> how many nodes it hides (label-filtered ones not counted)
  meta: ReadonlyMap<string, MetaEdge>;
}

/** Child -> parent along CONTAINS (G5 checks that every node has one parent and that there are no cycles). */
export function parentsOf(graph: GraphState): Map<string, string> {
  const parents = new Map<string, string>();
  graph.edges.forEach((e) => {
    if (e.type === "CONTAINS") parents.set(e.target, e.source);
  });
  return parents;
}

/** Ancestors, nearest first. A cycle in bad data ends the walk instead of hanging the page. */
export function ancestorsOf(id: string, parents: ReadonlyMap<string, string>): string[] {
  const seen = new Set([id]);
  for (let p = parents.get(id); p !== undefined && !seen.has(p); p = parents.get(p)) seen.add(p);
  return [...seen].slice(1);
}

export function computeView(
  graph: GraphState,
  parents: ReadonlyMap<string, string>,
  collapsed: ReadonlySet<string>,
  hiddenLabels: ReadonlySet<string>,
  hiddenTypes: ReadonlySet<string>,
): GraphView {
  const labelShown = (id: string) => {
    const n = graph.nodes.get(id);
    return !!n && !hiddenLabels.has(n.label);
  };
  const foldedInto = new Map<string, string>();
  const foldedCount = new Map<string, number>();
  const nodes = new Map(graph.nodes);
  graph.nodes.forEach((_, id) => {
    // the outermost collapsed ancestor; one that is filtered out cannot stand for anything, so it does not fold
    const top = collapsed.size ? ancestorsOf(id, parents).filter((a) => collapsed.has(a) && labelShown(a)).pop() : undefined;
    if (top !== undefined) {
      foldedInto.set(id, top);
      if (labelShown(id)) foldedCount.set(top, (foldedCount.get(top) ?? 0) + 1);
    }
    if (top !== undefined || !labelShown(id)) nodes.delete(id);
  });

  const edges = new Map(graph.edges);
  const meta = new Map<string, MetaEdge>();
  graph.edges.forEach((e, id) => {
    if (!hiddenTypes.has(e.type) && nodes.has(e.source) && nodes.has(e.target)) return;
    edges.delete(id);
    if (hiddenTypes.has(e.type) || !labelShown(e.source) || !labelShown(e.target)) return;
    let source = foldedInto.get(e.source) ?? e.source;
    let target = foldedInto.get(e.target) ?? e.target;
    if (source === target) return; // inside one cluster
    if (UNDIRECTED_TYPES.has(e.type) && source > target) [source, target] = [target, source];
    const key = JSON.stringify(["meta", e.type, source, target]);
    const m = meta.get(key);
    if (m) m.edges.push(id);
    else meta.set(key, { id: key, type: e.type, source, target, edges: [id] });
  });
  return { visible: { nodes, edges }, foldedInto, foldedCount, meta };
}

/** The node itself when it is drawn, else its nearest drawn ancestor. */
export function nearestVisible(id: string, parents: ReadonlyMap<string, string>, view: GraphView): string | null {
  return [id, ...ancestorsOf(id, parents)].find((x) => view.visible.nodes.has(x)) ?? null;
}

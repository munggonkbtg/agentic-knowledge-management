// Mirrors src/depgraph/viewer/models.py. Change both together.

export type Primitive = string | number | boolean | null;
export type PropValue = Primitive | Primitive[];

export interface GraphNode {
  id: string;
  label: string;
  doc_id: string | null;
  title: string;
  heading_path: string[];
  order: number | null;
  n_tokens: number | null;
  preview: string;
}

export interface GraphEdge {
  id: string;
  type: string;
  source: string;
  target: string;
  props: Record<string, PropValue>;
}

export interface GraphPayload {
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
  edges_truncated: boolean; // the edges among these nodes were capped (server max_edges)
  total_nodes: number | null;
}

export interface RunInfo {
  run_id: string;
  nodes: number;
}

export interface SchemaInfo {
  run_id: string;
  labels: Record<string, number>;
  types: Record<string, number>;
}

export interface SearchHit {
  node: GraphNode;
  matched: "heading" | "id" | "text";
}

export interface NodeDetail {
  node: GraphNode;
  properties: Record<string, PropValue>;
  degree: Record<string, number>;
}

export interface Dependents {
  node_id: string;
  direct: string[];
  two_hop: string[];
  graph: GraphPayload;
  complete: boolean | null; // false: DEPENDS may be missing now; null: the server cannot tell
  reason: string | null;
}

export type Direction = "out" | "in" | "both";

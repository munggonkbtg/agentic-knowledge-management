import type { Dependents, Direction, GraphPayload, NodeDetail, RunInfo, SchemaInfo, SearchHit } from "./types";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Param = string | number | readonly string[] | undefined;

/** Path plus query string. Arrays repeat the key (`types=A&types=B`); node ids with `/` and `#` are encoded. */
export function buildUrl(path: string, params: Record<string, Param> = {}): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined) continue;
    if (Array.isArray(value)) value.forEach((v) => qs.append(key, v));
    else qs.set(key, String(value));
  }
  const s = qs.toString();
  return s ? `${path}?${s}` : path;
}

export function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (typeof d?.msg === "string" ? d.msg : JSON.stringify(d))).join("; ");
  }
  return fallback;
}

/** The JSON body (null when empty), or an ApiError with the server's `detail`. */
export async function parse<T>(res: Response): Promise<T> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* empty or not JSON: keep the status text */
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(body, res.statusText || `HTTP ${res.status}`));
  return body as T;
}

export async function get<T>(path: string, params?: Record<string, Param>, signal?: AbortSignal): Promise<T> {
  return parse<T>(await fetch(buildUrl(path, params), { signal, headers: { Accept: "application/json" } }));
}

const ALL_LABELS = ["Document", "Section", "Passage", "Version"]; // NODE_LABELS in viewer/queries.py

/** The whole run. Above the server's cap: Documents and Sections, and above it again only Documents (the server's own
 * fallback). `truncated` and `total_nodes` always speak of the whole run, so a partial graph never looks complete. */
async function wholeGraph(runId: string, signal?: AbortSignal): Promise<GraphPayload> {
  const { max_nodes: limit } = await get<{ max_nodes: number }>("/api/capabilities", {}, signal);
  const load = (labels?: string[]) => get<GraphPayload>("/api/graph", { run_id: runId, labels, limit }, signal);
  const all = await load(ALL_LABELS);
  return all.truncated ? { ...(await load()), truncated: true, total_nodes: all.total_nodes } : all;
}

export const api = {
  runs: (signal?: AbortSignal) => get<RunInfo[]>("/api/runs", {}, signal),
  schema: (runId: string, signal?: AbortSignal) => get<SchemaInfo>("/api/schema", { run_id: runId }, signal),
  graph: wholeGraph,
  search: (runId: string, q: string, signal?: AbortSignal) =>
    get<SearchHit[]>("/api/search", { run_id: runId, q, limit: 20 }, signal),
  node: (runId: string, nodeId: string, signal?: AbortSignal) =>
    get<NodeDetail>("/api/node", { run_id: runId, node_id: nodeId }, signal),
  neighbours: (
    runId: string,
    nodeId: string,
    types: readonly string[],
    labels: readonly string[],
    direction: Direction,
    limit = 50,
  ) => get<GraphPayload>("/api/neighbours", { run_id: runId, node_id: nodeId, types, labels, direction, limit }),
  dependents: (runId: string, nodeId: string) =>
    get<Dependents>("/api/dependents", { run_id: runId, node_id: nodeId }),
};

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { Direction, GraphEdge } from "../api/types";
import type { MetaEdge } from "../graph/collapse";
import type { GraphState } from "../graph/merge";
import { labelColor, typeColor, UNDIRECTED_TYPES } from "../graph/style";
import { Icon } from "./Icon";
import { PropertyTable } from "./PropertyTable";
import { Select, type Option } from "./Select";

export type Selection = { kind: "node"; id: string } | { kind: "edge"; id: string };

interface Props {
  runId: string;
  selection: Selection;
  graph: GraphState;
  meta: MetaEdge | undefined; // set when the selected line stands for the relationships of a collapsed cluster
  busy: boolean;
  cluster: "open" | "collapsed" | null; // null: the node holds nothing to collapse
  onToggleCluster(id: string): void;
  onSelectEdge(id: string): void;
  dependsPending: boolean; // DEPENDS edges may be missing, so a count of 0 proves nothing
  onExpand(id: string, direction: Direction): void;
  onDependents(id: string): void;
  onRemove(id: string): void;
  onSelectNode(id: string): void;
  onClose(): void;
}

const DIRECTIONS: Option<Direction>[] = [
  { value: "both", label: "both ways" },
  { value: "out", label: "outgoing" },
  { value: "in", label: "incoming" },
];

function Chip({ text, color }: { text: string; color: string }) {
  return (
    <span className="chip" style={{ borderColor: color }}>
      <span className="dot" style={{ background: color }} aria-hidden />
      {text}
    </span>
  );
}

interface Links {
  graph: GraphState;
  onSelectNode(id: string): void;
  onSelectEdge(id: string): void;
}

/** The loaded relationships of a node, by type; `degree` counts all of them in Neo4j. */
function Connections({ id, degree, graph, onSelectNode, onSelectEdge }: Links & { id: string; degree: Record<string, number> }) {
  const byType = useMemo(() => {
    const found: Record<string, GraphEdge[]> = {};
    graph.edges.forEach((e) => {
      if (e.source === id || e.target === id) (found[e.type] ??= []).push(e);
    });
    return found;
  }, [graph, id]);
  return (
    <div className="connections">
      {Object.entries(degree).map(([type, n]) => {
        const edges = byType[type] ?? [];
        return (
          <details key={type} open={edges.length > 0 && edges.length <= 20}>
            <summary>
              <span className="swatch swatch-line" style={{ background: typeColor(type) }} aria-hidden />
              {type}
              <span className="num">{n}</span>
            </summary>
            <ul>
              {edges.map((e) => {
                const other = e.source === id ? e.target : e.source;
                const way = e.props.directed === false ? "with" : e.source === id ? "to" : "from";
                return (
                  <li key={e.id}>
                    <span className="muted small way">{way}</span>
                    <button type="button" className="link" onClick={() => onSelectNode(other)} title={other}>
                      {graph.nodes.get(other)?.title ?? other}
                    </button>
                    <button type="button" className="link small muted" onClick={() => onSelectEdge(e.id)} aria-label={`Details of this ${type} relationship`}>
                      details
                    </button>
                  </li>
                );
              })}
              {edges.length < n && <li className="muted small">{n - edges.length} not loaded; turn on their node label in the filter, then use Expand</li>}
            </ul>
          </details>
        );
      })}
      {Object.keys(degree).length === 0 && <p className="muted">none</p>}
    </div>
  );
}

function NodeDetails(p: Props & { id: string }) {
  const { runId, id, graph, busy, dependsPending, cluster, onToggleCluster, onExpand, onDependents, onRemove } = p;
  const [direction, setDirection] = useState<Direction>("both");
  const { data, error, isLoading } = useQuery({
    queryKey: ["node", runId, id],
    queryFn: ({ signal }) => api.node(runId, id, signal),
    staleTime: 5 * 60_000,
  });
  if (isLoading) return <p className="muted">Loading…</p>;
  if (error) return <p className="error">{(error as Error).message}</p>;
  if (!data) return null;
  const { node, properties, degree } = data;
  const total = Object.values(degree).reduce((a, b) => a + b, 0);
  return (
    <>
      <header className="details-head">
        <Chip text={node.label} color={labelColor(node.label)} />
        <h2>{node.title}</h2>
        {node.heading_path.length > 1 && <p className="crumbs">{node.heading_path.join(" › ")}</p>}
        {node.doc_id && node.doc_id !== node.id && (
          <p className="source small">
            <span className="muted">Source document </span>
            <button type="button" className="link" onClick={() => p.onSelectNode(node.doc_id!)} title={node.doc_id}>
              {graph.nodes.get(node.doc_id)?.title ?? node.doc_id}
            </button>
          </p>
        )}
      </header>

      <div className="actions">
        {cluster && (
          <button type="button" onClick={() => onToggleCluster(node.id)}>
            {cluster === "open" ? "Collapse cluster" : "Open cluster"}
          </button>
        )}
        <div className="split">
          <button type="button" className="primary" disabled={busy} title="Load this node's neighbours" onClick={() => onExpand(node.id, direction)}>
            Expand
          </button>
          <Select<Direction> label="Expand direction" value={direction} options={DIRECTIONS} onChange={setDirection} />
        </div>
        <button type="button" disabled={busy || (!degree.DEPENDS && !dependsPending)} onClick={() => onDependents(node.id)}
          title={degree.DEPENDS ? "Highlight sections that depend on this one" : "No DEPENDS relationships"}>
          Dependents
        </button>
        <button type="button" className="ghost" onClick={() => onRemove(node.id)}>
          Hide
        </button>
      </div>

      <section>
        <h3>Relationships ({total})</h3>
        <Connections id={node.id} degree={degree} graph={graph} onSelectNode={p.onSelectNode} onSelectEdge={p.onSelectEdge} />
      </section>

      <section>
        <h3>Properties</h3>
        <PropertyTable props={properties} />
      </section>
    </>
  );
}

function MetaDetails({ meta, graph, onSelectNode, onSelectEdge }: Links & { meta: MetaEdge }) {
  const title = (id: string) => graph.nodes.get(id)?.title ?? id;
  return (
    <>
      <header className="details-head">
        <Chip text={meta.type} color={typeColor(meta.type)} />
        <h2>
          {meta.edges.length} {meta.edges.length === 1 ? "relationship" : "relationships"} of a collapsed cluster
        </h2>
        <p className="crumbs">
          <button type="button" className="link" onClick={() => onSelectNode(meta.source)}>{title(meta.source)}</button>
          {UNDIRECTED_TYPES.has(meta.type) ? " and " : " to "}
          <button type="button" className="link" onClick={() => onSelectNode(meta.target)}>{title(meta.target)}</button>
        </p>
      </header>
      <section className="connections">
        <ul>
          {meta.edges.map((id) => {
            const e = graph.edges.get(id)!;
            return (
              <li key={id}>
                <button type="button" className="link" onClick={() => onSelectEdge(id)}>
                  {title(e.source)} – {title(e.target)}
                </button>
              </li>
            );
          })}
        </ul>
      </section>
    </>
  );
}

function EdgeDetails({ edge, graph, onSelectNode }: { edge: GraphEdge; graph: GraphState; onSelectNode(id: string): void }) {
  const end = (id: string) => {
    const n = graph.nodes.get(id);
    return (
      <button type="button" className="link endpoint" onClick={() => onSelectNode(id)} title={id}>
        {n?.title ?? id}
      </button>
    );
  };
  const { evidence_source, evidence_target, reason, ...rest } = edge.props;
  return (
    <>
      <header className="details-head">
        <Chip text={edge.type} color={typeColor(edge.type)} />
        <h2 className="endpoints">
          {end(edge.source)}
          <span className="arrow small">{edge.props.directed === false ? "related to" : "to"}</span>
          {end(edge.target)}
        </h2>
      </header>
      {(reason || evidence_source || evidence_target) && (
        <section className="evidence">
          <h3>Evidence</h3>
          {reason && <p>{String(reason)}</p>}
          {evidence_source && <blockquote><span className="muted small">source</span>{String(evidence_source)}</blockquote>}
          {evidence_target && <blockquote><span className="muted small">target</span>{String(evidence_target)}</blockquote>}
        </section>
      )}
      <section>
        <h3>Properties</h3>
        <PropertyTable props={rest} />
      </section>
    </>
  );
}

export function DetailsPanel(props: Props) {
  const { selection, graph, meta, onClose } = props;
  const edge = selection.kind === "edge" ? graph.edges.get(selection.id) : undefined;
  return (
    <aside className="details" aria-label="Details">
      <button type="button" className="icon close" onClick={onClose} aria-label="Close details">
        <Icon name="close" />
      </button>
      {selection.kind === "node" && <NodeDetails {...props} id={selection.id} />}
      {selection.kind === "edge" && edge && <EdgeDetails edge={edge} graph={graph} onSelectNode={props.onSelectNode} />}
      {meta && <MetaDetails meta={meta} graph={graph} onSelectNode={props.onSelectNode} onSelectEdge={props.onSelectEdge} />}
      {selection.kind === "edge" && !edge && !meta && <p className="muted">This relationship is no longer on screen.</p>}
    </aside>
  );
}

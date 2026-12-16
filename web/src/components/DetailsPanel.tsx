import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { Direction, GraphEdge } from "../api/types";
import type { GraphState } from "../graph/merge";
import { labelColor, typeColor } from "../graph/style";
import { Icon } from "./Icon";
import { PropertyTable } from "./PropertyTable";
import { Select, type Option } from "./Select";

export type Selection = { kind: "node"; id: string } | { kind: "edge"; id: string };

interface Props {
  runId: string;
  selection: Selection;
  graph: GraphState;
  busy: boolean;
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

function NodeDetails({ runId, id, busy, dependsPending, onExpand, onDependents, onRemove }: Props & { id: string }) {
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
      </header>

      <div className="actions">
        <div className="split">
          <button type="button" className="primary" disabled={busy} onClick={() => onExpand(node.id, direction)}>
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
        <ul className="degree">
          {Object.entries(degree).map(([t, n]) => (
            <li key={t}>
              <span className="swatch swatch-line" style={{ background: typeColor(t) }} aria-hidden />
              {t}
              <span className="num">{n}</span>
            </li>
          ))}
          {total === 0 && <li className="muted">none</li>}
        </ul>
      </section>

      <section>
        <h3>Properties</h3>
        <PropertyTable props={properties} />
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
  const { selection, graph, onClose } = props;
  const edge = selection.kind === "edge" ? graph.edges.get(selection.id) : undefined;
  return (
    <aside className="details" aria-label="Details">
      <button type="button" className="icon close" onClick={onClose} aria-label="Close details">
        <Icon name="close" />
      </button>
      {selection.kind === "node" && <NodeDetails {...props} id={selection.id} />}
      {selection.kind === "edge" && edge && <EdgeDetails edge={edge} graph={graph} onSelectNode={props.onSelectNode} />}
      {selection.kind === "edge" && !edge && <p className="muted">This relationship is no longer on screen.</p>}
    </aside>
  );
}

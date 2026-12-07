import { useState } from "react";
import type { PropValue } from "../api/types";

const LONG = 160;

function Value({ value }: { value: PropValue }) {
  const [open, setOpen] = useState(false);
  if (value === null) return <span className="muted">null</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">[]</span>;
    return (
      <ol className="prop-list">
        {value.map((v, i) => (
          <li key={i}>{String(v)}</li>
        ))}
      </ol>
    );
  }
  if (typeof value === "number") return <span className="num">{Number.isInteger(value) ? value : value.toFixed(4)}</span>;
  if (typeof value === "boolean") return <span className="num">{String(value)}</span>;
  if (value.length <= LONG) return <span className="prop-text">{value}</span>;
  return (
    <div>
      <p className="prop-text long">{open ? value : `${value.slice(0, LONG)}…`}</p>
      <button type="button" className="link" onClick={() => setOpen(!open)}>
        {open ? "Show less" : `Show all (${value.length.toLocaleString()} chars)`}
      </button>
    </div>
  );
}

export function PropertyTable({ props }: { props: Record<string, PropValue> }) {
  const keys = Object.keys(props).sort();
  if (keys.length === 0) return <p className="muted small">No properties</p>;
  return (
    <dl className="props">
      {keys.map((k) => (
        <div key={k} className="prop">
          <dt>{k}</dt>
          <dd>
            <Value value={props[k]} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

import { labelColor, typeColor } from "../graph/style";

interface Group {
  title: string;
  items: Record<string, number>; // name -> count in the whole run (from /api/schema)
  shown: Record<string, number>; // name -> count on screen
  hidden: ReadonlySet<string>;
  color(name: string): string;
  shape: "dot" | "line";
  onToggle(name: string): void;
}

function FilterGroup({ title, items, shown, hidden, color, shape, onToggle }: Group) {
  const names = Object.keys(items);
  return (
    <fieldset className="filter-group">
      <legend>{title}</legend>
      {names.length === 0 && <p className="muted small">None in this run</p>}
      {names.map((name) => (
        <label key={name} className="filter-row">
          <input type="checkbox" checked={!hidden.has(name)} onChange={() => onToggle(name)} />
          <span className={`swatch swatch-${shape}`} style={{ background: color(name) }} aria-hidden />
          <span className="filter-name">{name}</span>
          <span className="filter-count" title="on screen / in run">
            {shown[name] ?? 0}
            <span className="muted"> / {items[name]}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

interface Props {
  labels: Record<string, number>;
  types: Record<string, number>;
  shownLabels: Record<string, number>;
  shownTypes: Record<string, number>;
  hiddenLabels: ReadonlySet<string>;
  hiddenTypes: ReadonlySet<string>;
  onToggleLabel(name: string): void;
  onToggleType(name: string): void;
}

/** Filters double as the legend: each row shows the colour used on the canvas. */
export function FilterPanel(p: Props) {
  return (
    <div className="panel-section">
      <FilterGroup
        title="Node labels"
        items={p.labels}
        shown={p.shownLabels}
        hidden={p.hiddenLabels}
        color={labelColor}
        shape="dot"
        onToggle={p.onToggleLabel}
      />
      <FilterGroup
        title="Relationship types"
        items={p.types}
        shown={p.shownTypes}
        hidden={p.hiddenTypes}
        color={typeColor}
        shape="line"
        onToggle={p.onToggleType}
      />
    </div>
  );
}

import { isLayoutName, LAYOUTS, type LayoutName } from "../graph/layouts";

interface Props {
  disabled: boolean;
  layout: LayoutName;
  onLayout(name: LayoutName): void;
  onZoomIn(): void;
  onZoomOut(): void;
  onFit(): void;
  onRelayout(): void;
  onReset(): void;
  onExport(): void;
}

const Btn = ({ label, icon, onClick, disabled }: { label: string; icon: string; onClick(): void; disabled?: boolean }) => (
  <button type="button" className="icon" onClick={onClick} disabled={disabled} aria-label={label} title={label}>
    <span aria-hidden>{icon}</span>
  </button>
);

export function Toolbar(p: Props) {
  const current = LAYOUTS.find((l) => l.name === p.layout);
  return (
    <div className="toolbar" role="toolbar" aria-label="Canvas tools">
      <label className="layout-picker" title={current?.hint}>
        <span className="sr-only">Layout</span>
        <select
          value={p.layout}
          onChange={(e) => isLayoutName(e.target.value) && p.onLayout(e.target.value)}
          aria-label="Layout"
        >
          {LAYOUTS.map((l) => (
            <option key={l.name} value={l.name}>
              {l.label}
            </option>
          ))}
        </select>
      </label>
      <span className="toolbar-sep" />
      <Btn label="Zoom in" icon="+" onClick={p.onZoomIn} disabled={p.disabled} />
      <Btn label="Zoom out" icon="−" onClick={p.onZoomOut} disabled={p.disabled} />
      <Btn label="Fit to screen" icon="⤢" onClick={p.onFit} disabled={p.disabled} />
      <Btn label="Run the layout again" icon="⟳" onClick={p.onRelayout} disabled={p.disabled} />
      <span className="toolbar-sep" />
      <Btn label="Reset to overview" icon="⌂" onClick={p.onReset} />
      <Btn label="Export PNG" icon="⤓" onClick={p.onExport} disabled={p.disabled} />
    </div>
  );
}

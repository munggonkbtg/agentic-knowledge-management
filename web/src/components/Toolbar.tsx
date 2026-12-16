import { Icon, type IconName } from "./Icon";
import { LAYOUTS, type LayoutName } from "../graph/layouts";
import { Select } from "./Select";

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

const Btn = ({ label, icon, onClick, disabled }: { label: string; icon: IconName; onClick(): void; disabled?: boolean }) => (
  <button type="button" className="icon" onClick={onClick} disabled={disabled} aria-label={label} title={label}>
    <Icon name={icon} />
  </button>
);

const LAYOUT_OPTIONS = LAYOUTS.map((l) => ({ value: l.name, label: l.label, title: l.hint }));

export function Toolbar(p: Props) {
  return (
    <div className="toolbar" role="toolbar" aria-label="Canvas tools">
      <Select label="Layout" value={p.layout} options={LAYOUT_OPTIONS} onChange={p.onLayout} />
      <span className="toolbar-sep" />
      <Btn label="Zoom in" icon="plus" onClick={p.onZoomIn} disabled={p.disabled} />
      <Btn label="Zoom out" icon="minus" onClick={p.onZoomOut} disabled={p.disabled} />
      <Btn label="Fit to screen" icon="fit" onClick={p.onFit} disabled={p.disabled} />
      <Btn label="Run the layout again" icon="relayout" onClick={p.onRelayout} disabled={p.disabled} />
      <span className="toolbar-sep" />
      <Btn label="Reset to overview" icon="overview" onClick={p.onReset} />
      <Btn label="Export PNG" icon="download" onClick={p.onExport} disabled={p.disabled} />
    </div>
  );
}

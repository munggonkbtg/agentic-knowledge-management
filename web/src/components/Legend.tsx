import { labelColor, typeColor } from "../graph/style";

interface Props {
  labels: readonly string[]; // those the filters let through
  types: readonly string[];
}

/** The colours on the canvas, for when the sidebar, whose filters show them too, is closed. */
export function Legend({ labels, types }: Props) {
  return (
    <ul className="legend small" aria-label="Legend">
      {labels.map((l) => (
        <li key={l}>
          <span className="swatch swatch-dot" style={{ background: labelColor(l) }} aria-hidden />
          {l}
        </li>
      ))}
      {types.map((t) => (
        <li key={t}>
          <span className="swatch swatch-line" style={{ background: typeColor(t) }} aria-hidden />
          {t}
        </li>
      ))}
    </ul>
  );
}

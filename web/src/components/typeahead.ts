/**
 * The option that typing `text` jumps to, or -1. One letter (also repeated: "ggg") moves on to the next match after
 * `from`; a longer text may stay on the current option. Wraps around.
 */
export function typeahead(labels: readonly string[], text: string, from: number): number {
  const t = text.toLowerCase();
  const repeated = [...t].every((c) => c === t[0]);
  const query = repeated ? t[0] : t;
  const start = Math.max(0, repeated ? from + 1 : from);
  for (let i = 0; i < labels.length; i++) {
    const at = (start + i) % labels.length;
    if (labels[at].toLowerCase().startsWith(query)) return at;
  }
  return -1;
}

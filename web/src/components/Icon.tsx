const PATHS = {
  plus: "M8 3v10M3 8h10",
  minus: "M3 8h10",
  fit: "M3 6V3h3M10 3h3v3M13 10v3h-3M6 13H3v-3",
  relayout: "M13 8a5 5 0 1 1-1.5-3.5L13 6M13 3v3h-3",
  overview: "M3 7.5 8 3l5 4.5V13H3z",
  download: "M8 3v7M5 7.5 8 10.5l3-3M3 13h10",
  chevron: "M4 6l4 4 4-4",
  check: "M3 8.5 6.5 12 13 4.5",
  close: "M4 4l8 8M12 4l-8 8",
} as const;

export type IconName = keyof typeof PATHS;

/** A 16px stroke icon; the button around it carries the accessible name. */
export const Icon = ({ name }: { name: IconName }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={PATHS[name]} />
  </svg>
);

import type cytoscape from "cytoscape";

// Okabe-Ito colours: distinguishable with the common colour-vision deficiencies, readable on the dark canvas.
export const LABEL_COLORS: Record<string, string> = {
  Document: "#0072B2",
  Section: "#009E73",
  Passage: "#CC79A7",
  Version: "#F0E442",
};
export const TYPE_COLORS: Record<string, string> = {
  CONTAINS: "#8C8C8C",
  REFERENCES: "#56B4E9",
  RELATED: "#E69F00",
  DEPENDS: "#D55E00",
  NEXT_PASSAGE: "#CC79A7",
  HAS_VERSION: "#B8A800",
  SUPERSEDES: "#C3C8CC",
};
const FALLBACK = "#999999";

export const labelColor = (label: string): string => LABEL_COLORS[label] ?? FALLBACK;
export const typeColor = (type: string): string => TYPE_COLORS[type] ?? FALLBACK;

/** Edge types drawn without an arrow (stored with `directed: false`). */
export const UNDIRECTED_TYPES = new Set(["RELATED"]);

export interface Theme {
  text: string;
  textHalo: string;
  selection: string;
  font: string;
}

export function readTheme(): Theme {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  return {
    text: v("--fg", "#eceff2"),
    textHalo: v("--bg", "#0d1013"),
    selection: v("--fg", "#eceff2"),
    font: v("--font", "system-ui, sans-serif"),
  };
}

export function buildStyle(theme: Theme): cytoscape.StylesheetStyle[] {
  const labelRules = Object.entries(LABEL_COLORS).map(([label, color]) => ({
    selector: `node[label = "${label}"]`,
    style: { "background-color": color },
  }));
  const typeRules = Object.entries(TYPE_COLORS).map(([type, color]) => ({
    selector: `edge[type = "${type}"]`,
    style: { "line-color": color, "target-arrow-color": color },
  }));
  return [
    // around the bitmap shown while panning (GraphCanvas textureOnViewport)
    { selector: "core", style: { "outside-texture-bg-color": theme.textHalo, "outside-texture-bg-opacity": 1 } as cytoscape.Css.Core },
    {
      selector: "node",
      style: {
        "background-color": FALLBACK,
        shape: "ellipse",
        width: 20,
        height: 20,
        label: "data(short)",
        color: theme.text,
        "font-size": 10,
        "font-family": theme.font,
        "text-valign": "bottom",
        "text-margin-y": 4,
        "text-outline-color": theme.textHalo,
        "text-outline-width": 2,
        "min-zoomed-font-size": 8,
        "border-width": 0,
        "overlay-opacity": 0,
      },
    },
    {
      selector: 'node[label = "Document"]',
      // same shape as sections, about twice the diameter, so pages read as hubs
      // its font size follows the zoom (GraphCanvas applyDetail)
      style: { width: 44, height: 44, "font-weight": 500, "text-margin-y": 6, "z-index": 2 },
    },
    {
      selector: 'node[label = "Passage"]',
      // every node is a circle; size goes Document (44) > Section (20) > Passage (10)
      style: { width: 10, height: 10, "font-size": 8, "text-margin-y": 3 },
    },
    {
      selector: 'node[label = "Version"]',
      // a document's stored versions: small squares, so they never read as sections
      style: { shape: "round-rectangle", width: 14, height: 14, "font-size": 8, "text-margin-y": 3 },
    },
    ...labelRules,
    {
      selector: "node.collapsed",
      // a ring in its own colour, and larger the more it holds
      style: {
        width: "mapData(folded, 1, 80, 48, 110)",
        height: "mapData(folded, 1, 80, 48, 110)",
        "border-width": 6,
        "border-style": "double",
        "border-color": theme.text,
      },
    },
    {
      selector: "edge",
      style: {
        width: 1.6,
        "line-color": FALLBACK,
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "target-arrow-color": FALLBACK,
        "arrow-scale": 0.8,
        opacity: 0.75,
        "overlay-opacity": 0,
      },
    },
    ...typeRules,
    { selector: "edge[!directed]", style: { "target-arrow-shape": "none" } },
    { selector: 'edge[type = "DEPENDS"]', style: { width: 2.6, opacity: 0.95 } },
    { selector: 'edge[type = "RELATED"]', style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
    { selector: 'edge[type = "NEXT_PASSAGE"]', style: { width: 1.2, "line-style": "dotted", "arrow-scale": 0.6 } },
    { selector: 'edge[type = "HAS_VERSION"]', style: { width: 1.2, "arrow-scale": 0.6 } },
    { selector: 'edge[type = "SUPERSEDES"]', style: { width: 1.2, "line-style": "dashed", "line-dash-pattern": [3, 3], "arrow-scale": 0.6 } },
    {
      selector: "edge.meta",
      style: {
        width: "mapData(n, 1, 30, 5, 24)",
        label: "data(count)",
        opacity: 0.9,
        color: theme.text, // its font size follows the zoom, as a Document's does
        "text-outline-color": theme.textHalo,
      },
    },
    // far away: only the shape of the graph matters, and plain lines are the cheapest to draw
    { selector: "edge.far", style: { "target-arrow-shape": "none", "line-style": "solid", opacity: 0.5 } },
    {
      selector: "node:selected",
      style: { "border-width": 4, "border-color": theme.selection, "border-opacity": 1 },
    },
    {
      selector: "edge:selected",
      style: { width: 4, opacity: 1, label: "data(type)", "font-size": 9, color: theme.text,
        "text-background-color": theme.textHalo, "text-background-opacity": 1, "text-background-padding": "2px" },
    },
    { selector: ".hidden", style: { display: "none" } },
    { selector: ".faded", style: { opacity: 0.1 } },
    { selector: "node.dep-centre", style: { "border-width": 4, "border-color": TYPE_COLORS.DEPENDS } },
    { selector: "node.dep-direct", style: { "border-width": 3, "border-color": TYPE_COLORS.DEPENDS, "border-style": "solid" } },
    { selector: "node.dep-two", style: { "border-width": 3, "border-color": TYPE_COLORS.DEPENDS, "border-style": "dashed" } },
  ];
}

/** Node label on the canvas: the last heading, shortened. */
export function shortTitle(title: string, max = 28): string {
  return title.length > max ? `${title.slice(0, max - 1)}…` : title;
}

import type cytoscape from "cytoscape";

export type LayoutName = "force" | "hierarchical" | "concentric" | "circle" | "grid";

export const LAYOUTS: { name: LayoutName; label: string; hint: string }[] = [
  { name: "force", label: "Force", hint: "Related nodes pull together, everything else pushes apart" },
  { name: "hierarchical", label: "Hierarchical", hint: "Documents on top, then sections, then passages, along CONTAINS" },
  { name: "concentric", label: "Concentric", hint: "Documents in the centre, then sections by number of relationships" },
  { name: "circle", label: "Circle", hint: "Every node on one circle, grouped by document" },
  { name: "grid", label: "Grid", hint: "Rows grouped by document" },
];

export const isLayoutName = (v: unknown): v is LayoutName => LAYOUTS.some((l) => l.name === v);

// Ideal edge length per relationship type: structure stays short, similarity edges long, so the many RELATED
// edges do not pull every section into one ball.
// Passages sit close to their section and to each other (NEXT_PASSAGE), so a section reads as one small cluster.
const EDGE_LENGTH: Record<string, number> = {
  CONTAINS: 110, REFERENCES: 220, DEPENDS: 200, RELATED: 300, NEXT_PASSAGE: 50, HAS_VERSION: 70, SUPERSEDES: 50,
};
const EDGE_ELASTICITY: Record<string, number> = {
  CONTAINS: 0.45, REFERENCES: 0.15, DEPENDS: 0.25, RELATED: 0.02, NEXT_PASSAGE: 0.6, HAS_VERSION: 0.5, SUPERSEDES: 0.6,
};

const byDocument = (a: cytoscape.NodeSingular, b: cytoscape.NodeSingular) =>
  String(a.data("doc") ?? "").localeCompare(String(b.data("doc") ?? "")) ||
  (a.data("label") === "Document" ? -1 : b.data("label") === "Document" ? 1 : 0) ||
  Number(a.data("order") ?? 0) - Number(b.data("order") ?? 0);

const LARGE = 1000; // above this many nodes: a quicker force layout, and no animation

export interface RunOptions {
  animate: boolean;
  /** Keep these nodes where they are (force layout only): used when new nodes join an existing picture. */
  fixed?: cytoscape.NodeCollection;
}

export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** What is on screen. By class, not `:visible`: Cytoscape caches that one, and only a renderer clears the cache. */
export function drawnElements(cy: cytoscape.Core): cytoscape.Collection {
  const nodes = cy.nodes().not(".hidden");
  return nodes.union(nodes.edgesWith(nodes).not(".hidden"));
}

/** Run `name` over the drawn elements. Returns the started layout. */
export function runLayout(cy: cytoscape.Core, name: LayoutName, opts: RunOptions): cytoscape.Layouts {
  const visible = drawnElements(cy);
  const nodes = visible.nodes();
  const large = nodes.length > LARGE;
  const common = { animate: opts.animate && !large && !reducedMotion(), animationDuration: 500, animationEasing: "ease-out-cubic", padding: 40, fit: true };

  if (name === "hierarchical") {
    // rank along CONTAINS (document -> section -> subsection); other edge types would tangle the ranks
    const contains = visible.edges('[type = "CONTAINS"]');
    const eles = contains.nonempty() ? nodes.union(contains) : visible;
    return eles
      .layout({ ...common, name: "dagre", rankDir: "TB", nodeSep: 40, rankSep: 150, edgeSep: 10, ranker: "tight-tree" } as cytoscape.LayoutOptions)
      .run();
  }
  if (name === "concentric") {
    return visible
      .layout({
        ...common,
        name: "concentric",
        minNodeSpacing: 28,
        concentric: (n: cytoscape.NodeSingular) => (n.data("label") === "Document" ? 1000 : n.degree(false)),
        levelWidth: () => 4,
      } as cytoscape.LayoutOptions)
      .run();
  }
  if (name === "circle" || name === "grid") {
    return visible
      .layout({ ...common, name, sort: byDocument, avoidOverlap: true, spacingFactor: name === "grid" ? 1.4 : 1 } as cytoscape.LayoutOptions)
      .run();
  }

  const fixed = opts.fixed?.map((n: cytoscape.NodeSingular) => ({ nodeId: n.id(), position: { ...n.position() } }));
  return visible
    .layout({
      ...common,
      name: "fcose",
      quality: large ? "default" : "proof",
      randomize: !fixed,
      fit: !fixed,
      nodeRepulsion: (n: cytoscape.NodeSingular) =>
        n.data("label") === "Document" ? 120000 : n.data("label") === "Passage" ? 20000 : 60000,
      idealEdgeLength: (e: cytoscape.EdgeSingular) => EDGE_LENGTH[e.data("type")] ?? 120,
      edgeElasticity: (e: cytoscape.EdgeSingular) => EDGE_ELASTICITY[e.data("type")] ?? 0.2,
      nodeSeparation: 140,
      gravity: 0.04,
      gravityRange: 6,
      numIter: 3000,
      packComponents: true,
      fixedNodeConstraint: fixed,
    } as cytoscape.LayoutOptions)
    .run();
}

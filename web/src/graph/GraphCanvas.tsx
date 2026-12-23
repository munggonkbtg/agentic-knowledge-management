import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";
import fcose from "cytoscape-fcose";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { GraphEdge, GraphNode } from "../api/types";
import type { GraphView } from "./collapse";
import { drawnElements, reducedMotion, runLayout, type LayoutName } from "./layouts";
import type { GraphState } from "./merge";
import { Minimap } from "./Minimap";
import { buildStyle, readTheme, shortTitle, UNDIRECTED_TYPES } from "./style";

cytoscape.use(fcose);
cytoscape.use(dagre);

export interface Highlight {
  centre: string;
  direct: readonly string[];
  twoHop: readonly string[];
}

export interface GraphCanvasHandle {
  fit(): void;
  zoom(factor: number): void;
  relayout(): void;
  focus(id: string): void;
  png(): string | null;
}

interface Props {
  graph: GraphState;
  layout: LayoutName;
  view: GraphView;
  highlight: Highlight | null;
  selectedId: string | null; // the selected node or relationship; its neighbourhood stands out
  onSelectNode(id: string | null): void;
  onSelectEdge(id: string): void;
  onActivate(id: string): void; // double-click
}

const nodeData = (n: GraphNode) => ({
  id: n.id,
  label: n.label,
  title: n.title,
  short: shortTitle(n.title),
  doc: n.doc_id ?? n.id,
  order: n.order ?? 0,
});
const edgeData = (e: GraphEdge) => ({
  id: e.id,
  source: e.source,
  target: e.target,
  type: e.type,
  directed: e.props.directed !== false && !UNDIRECTED_TYPES.has(e.type),
});

const ms = (duration: number) => (reducedMotion() ? 0 : duration);
const MAX_FIXED = 800; // above this many placed nodes, a layout that holds them all in place is too slow
const FEW = 60; // this many new nodes (one Expand brings at most 50) then stay where they start
const FAR = 0.35; // below this zoom, relationships are drawn plain and faint

/** Add and remove elements so that the canvas holds exactly this graph. Collapsed-cluster lines belong to the view. */
function syncElements(cy: cytoscape.Core, { nodes, edges }: GraphState): void {
  cy.batch(() => {
    cy.elements().forEach((el) => {
      if (!el.hasClass("meta") && !(el.isNode() ? nodes : edges).has(el.id())) el.remove();
    });
    const fresh: cytoscape.ElementDefinition[] = [];
    nodes.forEach((n) => {
      if (cy.getElementById(n.id).empty()) fresh.push({ group: "nodes", data: nodeData(n) });
    });
    edges.forEach((e) => {
      if (cy.getElementById(e.id).empty()) fresh.push({ group: "edges", data: edgeData(e) });
    });
    cy.add(fresh);
  });
}

/** Show what the view shows. A folded node keeps its offset to the collapsed node, so dragging that one moves the
 * whole cluster. */
export function applyView(cy: cytoscape.Core, view: GraphView, titles: GraphState["nodes"]): void {
  cy.batch(() => {
    // put every opened node back before any new offset is taken: a passage may come before its section
    cy.nodes().forEach((n) => {
      const fold = n.scratch("_fold") as { into: string; x: number; y: number } | undefined;
      if (!fold || fold.into === view.foldedInto.get(n.id())) return;
      const at = cy.getElementById(fold.into);
      if (at.nonempty()) n.position({ x: at.position().x + fold.x, y: at.position().y + fold.y });
      n.removeScratch("_fold");
    });
    cy.nodes().forEach((n) => {
      const id = n.id();
      const into = view.foldedInto.get(id);
      if (into && !n.scratch("_fold")) {
        const at = cy.getElementById(into).position();
        n.scratch("_fold", { into, x: n.position().x - at.x, y: n.position().y - at.y });
      }
      const count = view.foldedCount.get(id) ?? 0;
      n.data({ short: shortTitle(titles.get(id)?.title ?? id) + (count ? ` (+${count})` : ""), folded: count });
      n.toggleClass("collapsed", count > 0);
      n.toggleClass("hidden", !view.visible.nodes.has(id));
    });
    cy.edges().forEach((e) => {
      if (e.hasClass("meta")) e.remove();
      else e.toggleClass("hidden", !view.visible.edges.has(e.id()));
    });
    cy.add(
      [...view.meta.values()].map((m) => ({
        group: "edges" as const,
        classes: "meta",
        data: { id: m.id, source: m.source, target: m.target, type: m.type, directed: !UNDIRECTED_TYPES.has(m.type), n: m.edges.length, count: `×${m.edges.length}` },
      })),
    );
  });
}

/** Lay out everything drawn, from scratch. Nodes that a filter hides are left behind, so they lose their place and get
 * a new one when they are shown again; folded ones follow their cluster. */
export function layoutAll(cy: cytoscape.Core, layout: LayoutName, animate: boolean): void {
  cy.batch(() => {
    cy.nodes().forEach((n) => {
      if (!n.hasClass("hidden")) n.scratch("_placed", true);
      else if (!n.scratch("_fold")) n.removeScratch("_placed");
    });
  });
  runLayout(cy, layout, { animate });
}

/** Give a place to the drawn nodes that have none, moving the others as little as possible. */
export function settle(cy: cytoscape.Core, layout: LayoutName): void {
  const drawn = drawnElements(cy).nodes();
  const placed = drawn.filter((n) => n.scratch("_placed") === true);
  const fresh = drawn.difference(placed);
  if (fresh.empty()) return;
  if (placed.empty() || layout !== "force") return layoutAll(cy, layout, placed.nonempty());
  if (placed.length > MAX_FIXED && fresh.length > FEW) return layoutAll(cy, layout, true);

  // start each new node beside a placed neighbour, on a spiral so that they do not cover each other
  const around = new Map<string, number>();
  cy.batch(() => {
    fresh.forEach((n) => {
      const beside = n.neighborhood().nodes().intersection(placed);
      const at = beside.nonempty() ? beside[0].position() : { x: 0, y: 0 };
      const key = beside.nonempty() ? beside[0].id() : "";
      const i = (around.get(key) ?? 0) + 1;
      around.set(key, i);
      const r = 30 * Math.sqrt(i + 1);
      n.position({ x: at.x + r * Math.cos(i * 2.4), y: at.y + r * Math.sin(i * 2.4) });
      n.scratch("_placed", true);
    });
  });
  if (placed.length <= MAX_FIXED) runLayout(cy, layout, { animate: true, fixed: placed });
}

function focusOn(cy: cytoscape.Core, id: string): void {
  const el = cy.getElementById(id);
  if (el.empty()) return;
  cy.resize(); // the details panel may just have opened: centre in the space that is left
  cy.stop(true, true).animate({ center: { eles: el }, zoom: Math.max(cy.zoom(), 1.1) }, { duration: ms(350) });
}

/** Document names and combined-line counts stay readable at any zoom; relationships lose their detail when far away.
 * Runs on zoom, so it only touches the elements when a step is crossed. */
function applyDetail(cy: cytoscape.Core, force = false): void {
  const step = Math.round(Math.log2(cy.zoom()) * 2);
  if (!force && cy.scratch("_step") === step) return;
  cy.scratch("_step", step);
  const far = 2 ** (step / 2) < FAR;
  const crossed = force || cy.scratch("_far") !== far;
  cy.scratch("_far", far);
  const size = Math.min(72, Math.max(12, 12 / 2 ** (step / 2)));
  cy.batch(() => {
    cy.elements('node[label = "Document"], edge.meta').style({ "font-size": size, "text-outline-width": size / 6 });
    if (crossed) cy.edges().not(".meta").toggleClass("far", far);
  });
}

export const GraphCanvas = forwardRef<GraphCanvasHandle, Props>(function GraphCanvas(props, ref) {
  const container = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const [cyReady, setCyReady] = useState<cytoscape.Core | null>(null); // for the minimap, which mounts after it
  const latest = useRef(props);
  latest.current = props;
  const busy = useRef(false);
  const waiting = useRef<string | null>(null);

  // create once
  useEffect(() => {
    const cy = cytoscape({
      container: container.current,
      style: buildStyle(readTheme()),
      wheelSensitivity: 0.25,
      minZoom: 0.05,
      maxZoom: 4,
      boxSelectionEnabled: false,
      textureOnViewport: true, // pan and zoom move one bitmap; the graph is drawn sharp again when they end
    });
    cy.on("tap", "node", (e) => latest.current.onSelectNode(e.target.id()));
    cy.on("tap", "edge", (e) => latest.current.onSelectEdge(e.target.id()));
    cy.on("tap", (e) => {
      if (e.target === cy) latest.current.onSelectNode(null);
    });
    cy.on("dbltap", "node", (e) => latest.current.onActivate(e.target.id()));
    cy.on("zoom", () => applyDetail(cy));
    // a layout ends by fitting the graph: a focus asked for meanwhile has to wait, or the fit undoes it
    cy.on("layoutstart", () => void (busy.current = true));
    cy.on("layoutstop", () => {
      busy.current = false;
      const id = waiting.current;
      waiting.current = null;
      if (id) focusOn(cy, id);
    });
    cyRef.current = cy;
    setCyReady(cy);

    // canvas text is measured when drawn: draw it again once the web font is there
    const { font } = readTheme();
    void Promise.all([400, 500].map((w) => document.fonts.load(`${w} 12px ${font}`))).then(() => {
      if (!cy.destroyed()) cy.style(buildStyle(readTheme()));
    });
    // the sidebar, the details panel and window resizes change the container size; Cytoscape must be told
    const resize = new ResizeObserver(() => {
      cy.resize();
      // the details panel opens over the right of the canvas: keep the node it is about in sight
      const picked = cy.nodes(":selected");
      if (picked.empty()) return;
      const over = picked[0].renderedPosition().x - (cy.width() - 60);
      if (over > 0 && !cy.animated()) cy.panBy({ x: -over, y: 0 });
    });
    if (container.current) resize.observe(container.current);
    return () => {
      resize.disconnect();
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    syncElements(cy, props.graph);
    applyView(cy, props.view, props.graph.nodes);
    settle(cy, latest.current.layout);
    applyDetail(cy, true); // new elements have no level of detail yet
  }, [props.graph, props.view]);

  // layout picker
  const firstLayout = useRef(true);
  useEffect(() => {
    if (firstLayout.current) {
      firstLayout.current = false;
      return;
    }
    const cy = cyRef.current;
    if (cy && cy.nodes().length) layoutAll(cy, props.layout, true);
  }, [props.layout]);

  // dependents highlight, else the neighbourhood of the selection
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass("faded dep-centre dep-direct dep-two").unselect();
      const picked = props.selectedId === null ? cy.collection() : cy.getElementById(props.selectedId);
      picked.select();
      const h = props.highlight;
      if (!h) {
        if (picked.empty()) return;
        const near = picked.isNode() ? picked.union(picked.connectedEdges(":visible")) : picked;
        cy.elements().difference(near.union(near.connectedNodes())).addClass("faded");
        return;
      }
      const ids = new Set([h.centre, ...h.direct, ...h.twoHop]);
      cy.nodes().forEach((n) => {
        if (!ids.has(n.id())) n.addClass("faded");
      });
      cy.edges().forEach((e) => {
        if (!(e.data("type") === "DEPENDS" && ids.has(e.source().id()) && ids.has(e.target().id()))) e.addClass("faded");
      });
      cy.getElementById(h.centre).addClass("dep-centre");
      h.direct.forEach((id) => cy.getElementById(id).addClass("dep-direct"));
      h.twoHop.forEach((id) => cy.getElementById(id).addClass("dep-two"));
    });
  }, [props.graph, props.view, props.highlight, props.selectedId]);

  useImperativeHandle(ref, () => ({
    fit: () => {
      const cy = cyRef.current;
      cy?.resize(); // a panel may just have opened or closed
      cy?.stop(true, true).animate({ fit: { eles: drawnElements(cy), padding: 40 } }, { duration: ms(300) });
    },
    zoom: (factor) => {
      const cy = cyRef.current;
      if (!cy) return;
      // finish any running pan / focus first, otherwise the zoom centre drifts
      cy.stop(true, true).animate(
        { zoom: { level: cy.zoom() * factor, position: { x: cy.width() / 2, y: cy.height() / 2 } } } as cytoscape.AnimationOptions,
        { duration: ms(150) },
      );
    },
    relayout: () => {
      const cy = cyRef.current;
      cy?.resize();
      if (cy && cy.nodes().length) layoutAll(cy, latest.current.layout, true);
    },
    focus: (id) => {
      const cy = cyRef.current;
      if (!cy) return;
      if (busy.current) waiting.current = id;
      else focusOn(cy, id);
    },
    png: () => {
      const cy = cyRef.current;
      if (!cy || cy.nodes().length === 0) return null;
      cy.edges().removeClass("far"); // the picture keeps its arrows, however far out the screen is zoomed
      const url = cy.png({ full: true, scale: 2, bg: readTheme().textHalo });
      applyDetail(cy, true);
      return url;
    },
  }));

  return (
    <>
      <div
        ref={container}
        className="canvas"
        role="img"
        aria-label="Graph canvas. Click a node or edge for details; double-click a node to collapse or expand its cluster."
      />
      {cyReady && <Minimap cy={cyReady} />}
    </>
  );
});

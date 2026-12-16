import cytoscape from "cytoscape";
import dagre from "cytoscape-dagre";
import fcose from "cytoscape-fcose";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { GraphEdge, GraphNode } from "../api/types";
import { reducedMotion, runLayout, type LayoutName } from "./layouts";
import type { GraphState } from "./merge";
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
  hiddenLabels: ReadonlySet<string>;
  hiddenTypes: ReadonlySet<string>;
  highlight: Highlight | null;
  onSelectNode(id: string | null): void;
  onSelectEdge(id: string): void;
  onExpand(id: string): void;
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
const MAX_FIXED = 800; // above this many nodes, new ones are placed around their anchor instead of a relayout

function applyFilters(cy: cytoscape.Core, labels: ReadonlySet<string>, types: ReadonlySet<string>): void {
  cy.batch(() => {
    cy.nodes().forEach((n) => {
      n.toggleClass("hidden", labels.has(n.data("label")));
    });
    cy.edges().forEach((e) => {
      e.toggleClass("hidden", types.has(e.data("type")));
    });
  });
}

export const GraphCanvas = forwardRef<GraphCanvasHandle, Props>(function GraphCanvas(props, ref) {
  const container = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const latest = useRef(props);
  latest.current = props;

  // create once
  useEffect(() => {
    const cy = cytoscape({
      container: container.current,
      style: buildStyle(readTheme()),
      wheelSensitivity: 0.25,
      minZoom: 0.05,
      maxZoom: 4,
      boxSelectionEnabled: false,
    });
    cy.on("tap", "node", (e) => latest.current.onSelectNode(e.target.id()));
    cy.on("tap", "edge", (e) => latest.current.onSelectEdge(e.target.id()));
    cy.on("tap", (e) => {
      if (e.target === cy) latest.current.onSelectNode(null);
    });
    cy.on("dbltap", "node", (e) => latest.current.onExpand(e.target.id()));
    cyRef.current = cy;

    // canvas text is measured when drawn: draw it again once the web font is there
    const { font } = readTheme();
    void Promise.all([400, 500].map((w) => document.fonts.load(`${w} 12px ${font}`))).then(() => {
      if (!cy.destroyed()) cy.style(buildStyle(readTheme()));
    });
    // the sidebar, the details panel and window resizes change the container size; Cytoscape must be told
    const resize = new ResizeObserver(() => cy.resize());
    if (container.current) resize.observe(container.current);
    return () => {
      resize.disconnect();
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  // sync elements with the graph state
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const { nodes, edges } = props.graph;
    const hadNodes = cy.nodes().length;

    cy.batch(() => {
      cy.elements().forEach((el) => {
        const id = el.id();
        const keep = el.isNode() ? nodes.has(id) : edges.has(id);
        if (!keep) el.remove();
      });
    });

    // start each new node next to an already placed neighbour, so the relayout moves things little
    const placedNeighbour = new Map<string, string>();
    edges.forEach((e) => {
      if (cy.getElementById(e.target).nonempty()) placedNeighbour.set(e.source, e.target);
      if (cy.getElementById(e.source).nonempty()) placedNeighbour.set(e.target, e.source);
    });
    const view = cy.extent();
    const fresh: cytoscape.ElementDefinition[] = [];
    nodes.forEach((n) => {
      if (cy.getElementById(n.id).nonempty()) return;
      const other = placedNeighbour.get(n.id);
      const base = other ? cy.getElementById(other).position() : { x: (view.x1 + view.x2) / 2, y: (view.y1 + view.y2) / 2 };
      const jitter = () => (Math.random() - 0.5) * 120;
      fresh.push({ group: "nodes", data: nodeData(n), position: { x: base.x + jitter(), y: base.y + jitter() } });
    });
    edges.forEach((e) => {
      if (cy.getElementById(e.id).empty()) fresh.push({ group: "edges", data: edgeData(e) });
    });
    if (fresh.length === 0) return;
    const added = cy.add(fresh);
    const { layout, hiddenLabels, hiddenTypes } = latest.current;
    applyFilters(cy, hiddenLabels, hiddenTypes); // lay out what will be visible

    if (hadNodes === 0) {
      runLayout(cy, layout, { animate: false });
    } else if (layout !== "force") {
      runLayout(cy, layout, { animate: true }); // the other layouts are deterministic: redo them whole
    } else if (hadNodes <= MAX_FIXED) {
      runLayout(cy, layout, { animate: true, fixed: cy.nodes(":visible").difference(added.nodes()) });
    } else {
      added.nodes().layout({ name: "concentric", animate: !reducedMotion(), fit: false } as cytoscape.LayoutOptions).run();
    }
  }, [props.graph]);

  // layout picker
  const firstLayout = useRef(true);
  useEffect(() => {
    if (firstLayout.current) {
      firstLayout.current = false;
      return;
    }
    const cy = cyRef.current;
    if (cy && cy.nodes().length) runLayout(cy, props.layout, { animate: true });
  }, [props.layout]);

  // filters
  useEffect(() => {
    const cy = cyRef.current;
    if (cy) applyFilters(cy, props.hiddenLabels, props.hiddenTypes);
  }, [props.hiddenLabels, props.hiddenTypes]);

  // dependents highlight
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass("faded dep-centre dep-direct dep-two");
      const h = props.highlight;
      if (!h) return;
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
  }, [props.graph, props.highlight]);

  useImperativeHandle(ref, () => ({
    fit: () => {
      const cy = cyRef.current;
      cy?.stop(true, true).animate({ fit: { eles: cy.elements(":visible"), padding: 40 } }, { duration: ms(300) });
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
      if (cy && cy.nodes().length) runLayout(cy, latest.current.layout, { animate: true });
    },
    focus: (id) => {
      const cy = cyRef.current;
      const el = cy?.getElementById(id);
      if (!cy || !el || el.empty()) return;
      cy.elements(":selected").unselect();
      el.select();
      cy.stop(true, true).animate({ center: { eles: el }, zoom: Math.max(cy.zoom(), 1.1) }, { duration: ms(350) });
    },
    png: () => {
      const cy = cyRef.current;
      if (!cy || cy.nodes().length === 0) return null;
      return cy.png({ full: true, scale: 2, bg: readTheme().textHalo });
    },
  }));

  return (
    <div
      ref={container}
      className="canvas"
      role="img"
      aria-label="Graph canvas. Click a node or edge for details; double-click a node to expand it."
    />
  );
});

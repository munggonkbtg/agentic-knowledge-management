import cytoscape from "cytoscape";
import fcose from "cytoscape-fcose";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { GraphEdge, GraphNode } from "../api/types";
import type { GraphState } from "./merge";
import { buildStyle, readTheme, shortTitle, UNDIRECTED_TYPES } from "./style";

cytoscape.use(fcose);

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
  hiddenLabels: ReadonlySet<string>;
  hiddenTypes: ReadonlySet<string>;
  highlight: Highlight | null;
  onSelectNode(id: string | null): void;
  onSelectEdge(id: string): void;
  onExpand(id: string): void;
}

const nodeData = (n: GraphNode) => ({ id: n.id, label: n.label, title: n.title, short: shortTitle(n.title) });
const edgeData = (e: GraphEdge) => ({
  id: e.id,
  source: e.source,
  target: e.target,
  type: e.type,
  directed: e.props.directed !== false && !UNDIRECTED_TYPES.has(e.type),
});

const LAYOUT_BASE = { name: "fcose", quality: "default", nodeRepulsion: 6500, idealEdgeLength: 90, padding: 40 };
const MAX_FIXED = 800; // above this, new elements are laid out around their anchor instead of re-running fcose

export const GraphCanvas = forwardRef<GraphCanvasHandle, Props>(function GraphCanvas(props, ref) {
  const container = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const handlers = useRef(props);
  handlers.current = props;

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
    cy.on("tap", "node", (e) => handlers.current.onSelectNode(e.target.id()));
    cy.on("tap", "edge", (e) => handlers.current.onSelectEdge(e.target.id()));
    cy.on("tap", (e) => {
      if (e.target === cy) handlers.current.onSelectNode(null);
    });
    cy.on("dbltap", "node", (e) => handlers.current.onExpand(e.target.id()));
    cyRef.current = cy;

    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const restyle = () => cy.style(buildStyle(readTheme()));
    media.addEventListener("change", restyle);
    // the details panel and window resizes change the container size; Cytoscape must be told
    const resize = new ResizeObserver(() => cy.resize());
    if (container.current) resize.observe(container.current);
    return () => {
      resize.disconnect();
      media.removeEventListener("change", restyle);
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
    const centre = cy.extent();
    const fresh: cytoscape.ElementDefinition[] = [];
    nodes.forEach((n) => {
      if (cy.getElementById(n.id).nonempty()) return;
      const other = placedNeighbour.get(n.id);
      const base = other ? cy.getElementById(other).position() : { x: (centre.x1 + centre.x2) / 2, y: (centre.y1 + centre.y2) / 2 };
      const jitter = () => (Math.random() - 0.5) * 80;
      fresh.push({ group: "nodes", data: nodeData(n), position: { x: base.x + jitter(), y: base.y + jitter() } });
    });
    edges.forEach((e) => {
      if (cy.getElementById(e.id).empty()) fresh.push({ group: "edges", data: edgeData(e) });
    });
    if (fresh.length === 0) return;
    const added = cy.add(fresh);

    if (hadNodes === 0) {
      cy.layout({ ...LAYOUT_BASE, randomize: true, animate: false } as cytoscape.LayoutOptions).run();
      cy.fit(undefined, 40);
    } else if (hadNodes <= MAX_FIXED) {
      const old = cy.nodes().difference(added.nodes()) as cytoscape.NodeCollection;
      const fixed = old.map((n: cytoscape.NodeSingular) => ({ nodeId: n.id(), position: { ...n.position() } }));
      cy.layout({ ...LAYOUT_BASE, randomize: false, animate: true, animationDuration: 400, fixedNodeConstraint: fixed } as cytoscape.LayoutOptions).run();
    } else {
      added.nodes().layout({ name: "concentric", animate: true, fit: false, boundingBox: undefined } as cytoscape.LayoutOptions).run();
    }
  }, [props.graph]);

  // filters
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.nodes().forEach((n) => {
        n.toggleClass("hidden", props.hiddenLabels.has(n.data("label")));
      });
      cy.edges().forEach((e) => {
        e.toggleClass("hidden", props.hiddenTypes.has(e.data("type")));
      });
    });
  }, [props.graph, props.hiddenLabels, props.hiddenTypes]);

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
    fit: () => cyRef.current?.animate({ fit: { eles: cyRef.current.elements(":visible"), padding: 40 } }, { duration: 300 }),
    zoom: (factor) => {
      const cy = cyRef.current;
      if (!cy) return;
      cy.animate(
        { zoom: { level: cy.zoom() * factor, position: { x: cy.width() / 2, y: cy.height() / 2 } } } as cytoscape.AnimationOptions,
        { duration: 150 },
      );
    },
    relayout: () => {
      const cy = cyRef.current;
      if (cy && cy.nodes().length) cy.layout({ ...LAYOUT_BASE, randomize: true, animate: true, animationDuration: 500 } as cytoscape.LayoutOptions).run();
    },
    focus: (id) => {
      const cy = cyRef.current;
      const el = cy?.getElementById(id);
      if (!cy || !el || el.empty()) return;
      cy.elements(":selected").unselect();
      el.select();
      cy.animate({ center: { eles: el }, zoom: Math.max(cy.zoom(), 1.1) }, { duration: 350 });
    },
    png: () => {
      const cy = cyRef.current;
      if (!cy || cy.nodes().length === 0) return null;
      return cy.png({ full: true, scale: 2, bg: readTheme().textHalo });
    },
  }));

  return <div ref={container} className="canvas" role="img" aria-label="Graph canvas. Click a node or edge for details; double-click a node to expand it." />;
});

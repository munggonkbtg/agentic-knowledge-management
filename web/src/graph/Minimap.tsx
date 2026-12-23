import type cytoscape from "cytoscape";
import { useEffect, useRef, type PointerEvent } from "react";
import { labelColor, readTheme } from "./style";

const W = 180;
const H = 120;
const PAD = 8;

/** Every drawn node as a dot, plus the part of the graph on screen. Click or drag to move there. */
export function Minimap({ cy }: { cy: cytoscape.Core }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const frame = useRef({ scale: 1, x: 0, y: 0 }); // map = graph * scale + (x, y)

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    const ratio = window.devicePixelRatio || 1;
    ctx.canvas.width = W * ratio;
    ctx.canvas.height = H * ratio;
    const { text } = readTheme();
    let pending = 0;
    const draw = () => {
      pending = 0;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, W, H);
      const dots: { x: number; y: number; label: string }[] = [];
      let [x1, y1, x2, y2] = [Infinity, Infinity, -Infinity, -Infinity];
      cy.nodes().forEach((n) => {
        if (n.hasClass("hidden")) return;
        const { x, y } = n.position();
        dots.push({ x, y, label: n.data("label") });
        x1 = Math.min(x1, x);
        y1 = Math.min(y1, y);
        x2 = Math.max(x2, x);
        y2 = Math.max(y2, y);
      });
      if (dots.length === 0) return;
      const scale = Math.min((W - 2 * PAD) / Math.max(x2 - x1, 1), (H - 2 * PAD) / Math.max(y2 - y1, 1));
      const f = { scale, x: W / 2 - ((x1 + x2) / 2) * scale, y: H / 2 - ((y1 + y2) / 2) * scale };
      frame.current = f;
      for (const d of dots) {
        const r = d.label === "Document" ? 2.5 : 1.2;
        ctx.fillStyle = labelColor(d.label);
        ctx.fillRect(d.x * f.scale + f.x - r, d.y * f.scale + f.y - r, 2 * r, 2 * r);
      }
      const view = cy.extent();
      ctx.strokeStyle = text;
      ctx.strokeRect(view.x1 * f.scale + f.x, view.y1 * f.scale + f.y, view.w * f.scale, view.h * f.scale);
    };
    // `render` fires for every pan, zoom, drag and layout step; one drawing per frame is enough
    const schedule = () => {
      pending ||= requestAnimationFrame(draw);
    };
    cy.on("render", schedule);
    schedule();
    return () => {
      cancelAnimationFrame(pending);
      cy.off("render", schedule);
    };
  }, [cy]);

  const go = (e: PointerEvent<HTMLCanvasElement>) => {
    if (e.buttons === 0) return;
    const box = e.currentTarget.getBoundingClientRect();
    const f = frame.current;
    const x = (e.clientX - box.left - f.x) / f.scale;
    const y = (e.clientY - box.top - f.y) / f.scale;
    cy.stop(true);
    cy.pan({ x: cy.width() / 2 - x * cy.zoom(), y: cy.height() / 2 - y * cy.zoom() });
  };

  return (
    <canvas
      ref={canvas}
      className="minimap"
      style={{ width: W, height: H }}
      aria-hidden
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        go(e);
      }}
      onPointerMove={go}
    />
  );
}

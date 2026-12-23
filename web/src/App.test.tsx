// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, forwardRef } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

// the canvas needs a real browser, and the upload panel has its own data: only their buttons matter here
vi.mock("./graph/GraphCanvas", () => ({
  GraphCanvas: forwardRef(function Canvas({ onActivate, onSelectNode }: { onActivate(id: string): void; onSelectNode(id: string): void }, _ref) {
    return (
      <>
        <button onClick={() => onActivate("old.md")}>expand</button>
        <button className="select-node" onClick={() => onSelectNode("old.md")}>select</button>
      </>
    );
  }),
}));
vi.mock("./upload/UploadPanel", () => ({
  UploadPanel: ({ onShow }: { onShow(id: string): void }) => <button onClick={() => onShow("new.md")}>show</button>,
}));

const node = (id: string) => ({ id, label: "Document", doc_id: id, title: id, heading_path: [id], order: 0, n_tokens: 1, preview: "" });
const payload = (id: string) => ({ nodes: [node(id)], edges: [], truncated: false, total_nodes: 1 });

afterEach(() => vi.unstubAllGlobals());

it("shows an uploaded page in the upload's run, and drops an answer for the run left behind", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  const asked: string[] = [];
  let answerOld = (_: Response) => {};
  vi.stubGlobal("fetch", (url: string) => {
    const u = new URL(url, "http://x");
    const run = u.searchParams.get("run_id");
    const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body)));
    if (u.pathname === "/api/runs") return json([{ run_id: "A", nodes: 1 }, { run_id: "B", nodes: 1 }]);
    if (u.pathname === "/api/capabilities") return json({ uploads: true, limits: null, kb_state: "in_sync", pending_sections: 0, run_id: "B", docs_dir: "docs" });
    if (u.pathname === "/api/schema") return json({ run_id: run, labels: { Document: 1 }, types: { CONTAINS: 1 } });
    if (u.pathname === "/api/graph") return json(payload(`${run}.md`));
    if (u.pathname === "/api/neighbours") {
      asked.push(`${run} ${u.searchParams.get("node_id")}`);
      return run === "A" ? new Promise<Response>((r) => (answerOld = r)) : json(payload("new.md"));
    }
    return json({ node: node("new.md"), properties: {}, degree: {} });
  });
  const root = document.body.appendChild(document.createElement("div"));
  const app = createRoot(root);
  const click = (text: string) =>
    act(async () => [...root.querySelectorAll("button")].find((b) => b.textContent === text)!.click());
  const settled = (check: () => void) =>
    vi.waitFor(async () => {
      await act(() => new Promise((r) => setTimeout(r, 10)));
      check();
    });
  const loaded = () => root.querySelector(".stats")!.textContent;
  await act(async () => app.render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>));
  await settled(() => expect(loaded()).toContain("1 nodes"));

  await click("expand"); // in run A, still waiting for its answer
  await click("Upload");
  await click("show");
  await settled(() => expect(asked).toEqual(["A old.md", "B new.md"]));
  await settled(() => expect(loaded()).toContain("2 nodes")); // B.md and new.md
  await act(async () => answerOld(new Response(JSON.stringify(payload("old.md")))));
  expect(loaded()).toContain("2 nodes");
  await act(async () => app.unmount());
});

type Route = (u: URL) => Promise<Response> | undefined;
const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body)));
const caps = (kb_state: string) => ({ uploads: true, limits: null, kb_state, pending_sections: 0, run_id: "A", docs_dir: "docs" });

async function mount(route: Route) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  window.localStorage.clear();
  vi.stubGlobal("fetch", (url: string) => {
    const u = new URL(url, "http://x");
    const run = u.searchParams.get("run_id");
    const routed = route(u);
    if (routed) return routed;
    if (u.pathname === "/api/runs") return json([{ run_id: "A", nodes: 1 }, { run_id: "B", nodes: 1 }]);
    if (u.pathname === "/api/capabilities") return json(caps("in_sync"));
    if (u.pathname === "/api/schema") return json({ run_id: run, labels: { Document: 1 }, types: { CONTAINS: 1 } });
    if (u.pathname === "/api/graph") return json(payload(`${run}.md`));
    return json({ node: node("x.md"), properties: {}, degree: {} });
  });
  const root = document.body.appendChild(document.createElement("div"));
  const app = createRoot(root);
  await act(async () => app.render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>));
  const settled = (check: () => void, timeout = 1000) =>
    vi.waitFor(
      async () => {
        await act(() => new Promise((r) => setTimeout(r, 10)));
        check();
      },
      { timeout },
    );
  return { root, app, settled, loaded: () => root.querySelector(".stats")!.textContent };
}

it("refreshes the graph when a job ends while the upload panel is closed", async () => {
  let graphCalls = 0;
  let state = "updating";
  const { root, app, settled } = await mount((u) => {
    if (u.pathname === "/api/capabilities") return json(caps(state));
    if (u.pathname === "/api/graph") graphCalls += 1;
    return undefined;
  });
  await settled(() => expect(graphCalls).toBe(1));
  state = "in_sync"; // the job ends; the panel was never open, so only the capabilities poll (every 3 s) sees it
  await settled(() => expect(graphCalls).toBe(2), 5000);
  expect(root.textContent).toContain("The graph is updated.");
  await act(async () => app.unmount());
}, 15_000); // waits for the real 3 s capabilities poll

it("clears the old run's graph when another run is picked", async () => {
  const { root, app, settled, loaded } = await mount((u) =>
    u.pathname === "/api/graph" && u.searchParams.get("run_id") === "B" ? new Promise<Response>(() => {}) : undefined,
  );
  await settled(() => expect(loaded()).toContain("1 nodes"));
  await act(async () => (root.querySelector('[role="combobox"][aria-label="Run"]') as HTMLButtonElement).click());
  await act(async () => [...root.querySelectorAll('[role="option"]')].find((o) => o.textContent?.startsWith("B"))!.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await settled(() => expect(loaded()).toContain("0 nodes")); // B's overview has not come back: A's nodes are gone
  await act(async () => app.unmount());
});

it("opens on pages and sections, counts what is drawn, and folds a page on double-click", async () => {
  const n = (id: string, label: string) => ({ ...node(id), label });
  const e = (id: string, type: string, source: string, target: string) => ({ id, type, source, target, props: {} });
  const { root, app, settled, loaded } = await mount((u) => {
    if (u.pathname === "/api/schema") return json({ run_id: "A", labels: { Document: 2, Section: 1, Passage: 1 }, types: { CONTAINS: 2, RELATED: 1 } });
    if (u.pathname === "/api/node") return json({ node: n("old.md", "Document"), properties: {}, degree: {} });
    if (u.pathname !== "/api/graph") return undefined;
    return json({
      nodes: [n("old.md", "Document"), n("b.md", "Document"), n("s", "Section"), n("p", "Passage")],
      edges: [e("1", "CONTAINS", "old.md", "s"), e("2", "CONTAINS", "s", "p"), e("3", "RELATED", "s", "b.md")],
      truncated: false, edges_truncated: false, total_nodes: 4,
    });
  });
  await settled(() => expect(loaded()).toBe("3 nodes, 2 relationships on screen · 4 and 3 in this run"));
  const activate = [...root.querySelectorAll("button")].find((b) => b.textContent === "expand")!; // double-clicks old.md
  await act(async () => activate.click());
  expect(loaded()).toBe("2 nodes, 0 relationships on screen (+1 combined between clusters) · 4 and 3 in this run");
  await act(async () => activate.click());
  expect(loaded()).toContain("3 nodes, 2 relationships");

  // hiding a collapsed page hides what is in it too
  await act(async () => activate.click());
  await act(async () => (root.querySelector(".select-node") as HTMLButtonElement).click());
  const hide = () => [...root.querySelectorAll("button")].find((b) => b.textContent === "Hide");
  await settled(() => expect(hide()).toBeTruthy());
  await act(async () => hide()!.click());
  expect(loaded()).toContain("1 nodes, 0 relationships");
  await act(async () => app.unmount());
});

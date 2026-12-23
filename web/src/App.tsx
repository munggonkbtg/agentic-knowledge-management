import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api/client";
import type { Direction, GraphPayload, SearchHit } from "./api/types";
import { uploads, type Job, type KbState } from "./api/uploads";
import { DetailsPanel, type Selection } from "./components/DetailsPanel";
import { FilterPanel } from "./components/FilterPanel";
import { SearchBox } from "./components/SearchBox";
import { Select } from "./components/Select";
import { Toolbar } from "./components/Toolbar";
import { Legend } from "./components/Legend";
import { ancestorsOf, computeView, nearestVisible, parentsOf } from "./graph/collapse";
import { GraphCanvas, type GraphCanvasHandle, type Highlight } from "./graph/GraphCanvas";
import { isLayoutName, type LayoutName } from "./graph/layouts";
import { countBy, emptyGraph, mergeGraph, removeNodes, type GraphState } from "./graph/merge";
import { UploadPanel } from "./upload/UploadPanel";

const RUN_KEY = "depgraph-viz:run";
const LAYOUT_KEY = "depgraph-viz:layout";
const UPLOAD_JOB_KEY = "depgraph-viz:upload-job";
const KB_STATE: Record<KbState, string> = {
  in_sync: "Up to date",
  updating: "Updating…",
  depends_pending: "DEPENDS pending",
  stale: "Needs attention",
};
// loaded with the rest, but not drawn at first: the graph opens as a map of pages and sections
const DEFAULT_HIDDEN_LABELS = ["Passage", "Version"];
// below this width the sidebar is an overlay that starts closed (matches the CSS breakpoint)
const NARROW = "(max-width: 900px)";
const isNarrow = () => window.matchMedia(NARROW).matches;
const storage = {
  get: (k: string) => {
    try {
      return window.localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string) => {
    try {
      window.localStorage.setItem(k, v);
    } catch {
      /* storage unavailable: the choice is just not remembered */
    }
  },
};

interface Notice {
  id: number;
  kind: "info" | "error";
  text: string;
}

function toggle(set: ReadonlySet<string>, name: string): Set<string> {
  const next = new Set(set);
  if (next.has(name)) next.delete(name);
  else next.add(name);
  return next;
}

export default function App() {
  const canvas = useRef<GraphCanvasHandle>(null);
  const [runId, setRunId] = useState<string | null>(() => storage.get(RUN_KEY));
  const [graph, setGraph] = useState<GraphState>(emptyGraph);
  // the graph as last rendered (expand also moves it on as soon as it merges): a setGraph updater runs later,
  // during render, so it cannot report what it added
  const graphRef = useRef(graph);
  graphRef.current = graph;
  // the run on screen: an answer for another one came too late and is dropped
  const runRef = useRef(runId);
  runRef.current = runId;
  const [toShow, setToShow] = useState<{ runId: string; docId: string } | null>(null);
  const [hiddenLabels, setHiddenLabels] = useState<ReadonlySet<string>>(() => new Set(DEFAULT_HIDDEN_LABELS));
  const [hiddenTypes, setHiddenTypes] = useState<ReadonlySet<string>>(new Set());
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const [selection, setSelection] = useState<Selection | null>(null);
  const [highlight, setHighlight] = useState<Highlight | null>(null);
  const [busy, setBusy] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(() => !isNarrow());
  const [layout, setLayout] = useState<LayoutName>(() => {
    const saved = storage.get(LAYOUT_KEY);
    return isLayoutName(saved) ? saved : "force";
  });
  const [notices, setNotices] = useState<Notice[]>([]);
  const qc = useQueryClient();
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadJob, setUploadJobState] = useState<string | null>(() => storage.get(UPLOAD_JOB_KEY));
  const setUploadJob = useCallback((id: string | null) => {
    setUploadJobState(id);
    storage.set(UPLOAD_JOB_KEY, id ?? "");
  }, []);

  useEffect(() => storage.set(LAYOUT_KEY, layout), [layout]);

  // crossing the breakpoint resets the sidebar to that width's default (open on wide, closed on narrow)
  useEffect(() => {
    const media = window.matchMedia(NARROW);
    const onChange = () => setSidebarOpen(!media.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  const notify = useCallback((kind: Notice["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setNotices((n) => [...n.slice(-2), { id, kind, text }]);
    window.setTimeout(() => setNotices((n) => n.filter((x) => x.id !== id)), kind === "error" ? 8000 : 4500);
  }, []);

  const runs = useQuery({ queryKey: ["runs"], queryFn: ({ signal }) => api.runs(signal), staleTime: 60_000 });
  // uploads exist only when the server says so (DEPGRAPH_VIZ_UPLOAD_CONFIG on a loopback host)
  const caps = useQuery({
    queryKey: ["capabilities"],
    queryFn: uploads.capabilities,
    staleTime: 10_000,
    refetchInterval: (q) => (q.state.data?.kb_state === "updating" ? 3000 : false),
  });
  const canUpload = caps.data?.uploads === true;

  // pick a run: the remembered one if it still exists, else the first
  useEffect(() => {
    if (!runs.data?.length) return;
    if (!runId || !runs.data.some((r) => r.run_id === runId)) setRunId(runs.data[0].run_id);
  }, [runs.data, runId]);
  useEffect(() => {
    if (runId) storage.set(RUN_KEY, runId);
  }, [runId]);

  const schema = useQuery({
    queryKey: ["schema", runId],
    queryFn: ({ signal }) => api.schema(runId!, signal),
    enabled: !!runId,
    staleTime: 60_000,
  });
  const overview = useQuery({
    queryKey: ["graph", runId],
    queryFn: ({ signal }) => api.graph(runId!, signal),
    enabled: !!runId,
    staleTime: Infinity,
  });

  // another run: nothing of the old one stays on screen (its overview may still be loading, or not cached)
  const selectRun = useCallback(
    (id: string) => {
      if (id === runId) return;
      setRunId(id);
      setGraph(emptyGraph());
      setCollapsed(new Set());
      setSelection(null);
      setHighlight(null);
    },
    [runId],
  );

  const loadOverview = useCallback((payload: GraphPayload) => {
    setGraph(mergeGraph(emptyGraph(), payload).graph);
    setSelection(null);
    setHighlight(null);
  }, []);

  useEffect(() => {
    if (overview.data) loadOverview(overview.data);
  }, [overview.data, loadOverview]);

  const visibleTypes = useMemo(
    () => Object.keys(schema.data?.types ?? {}).filter((t) => !hiddenTypes.has(t)),
    [schema.data, hiddenTypes],
  );

  const visibleLabels = useMemo(
    () => Object.keys(schema.data?.labels ?? {}).filter((l) => !hiddenLabels.has(l)),
    [schema.data, hiddenLabels],
  );

  const parents = useMemo(() => parentsOf(graph), [graph]);
  const view = useMemo(
    () => computeView(graph, parents, collapsed, hiddenLabels, hiddenTypes),
    [graph, parents, collapsed, hiddenLabels, hiddenTypes],
  );
  const viewRef = useRef(view);
  viewRef.current = view;
  // nodes that hold something the label filter would draw: only these can collapse
  const clusters = useMemo(() => {
    const found = new Set<string>();
    parents.forEach((parent, child) => {
      if (!hiddenLabels.has(graph.nodes.get(child)!.label)) found.add(parent);
    });
    return found;
  }, [graph, parents, hiddenLabels]);

  /** Open every collapsed cluster these nodes are in. */
  const reveal = useCallback((ids: readonly string[]) => {
    const up = parentsOf(graphRef.current);
    const open = new Set(ids.flatMap((id) => ancestorsOf(id, up)));
    setCollapsed((c) => ([...c].some((id) => open.has(id)) ? new Set([...c].filter((id) => !open.has(id))) : c));
  }, []);
  /** Centre a node once what was just set has rendered; one that the label filter hides is shown by its parent. */
  const focusSoon = useCallback((id: string) => {
    window.setTimeout(() => {
      const at = nearestVisible(id, parentsOf(graphRef.current), viewRef.current);
      if (at) canvas.current?.focus(at);
    }, 0);
  }, []);
  const goTo = useCallback(
    (id: string) => {
      reveal([id]);
      setSelection({ kind: "node", id });
      focusSoon(id);
    },
    [reveal, focusSoon],
  );
  const selectEdge = useCallback(
    (id: string) => {
      const e = graphRef.current.edges.get(id);
      if (e) reveal([e.source, e.target]);
      setUploadOpen(false);
      setSelection({ kind: "edge", id });
    },
    [reveal],
  );

  const complete = !!overview.data && !overview.data.truncated && !overview.data.edges_truncated;
  const toggleLabel = useCallback(
    (name: string) => {
      if (!complete && name === "Passage" && hiddenLabels.has(name)) {
        notify("info", "Passages load when you expand a section.");
      }
      if (!complete && name === "Version" && hiddenLabels.has(name)) {
        notify("info", "Versions load when you expand a document.");
      }
      setHiddenLabels((h) => toggle(h, name));
    },
    [hiddenLabels, notify, complete],
  );

  const expand = useCallback(
    async (id: string, direction: Direction = "both", focus = false) => {
      if (!runId) return;
      // before the schema arrives there are no types or labels to send, so nothing is "hidden" yet
      if (!schema.data) {
        notify("info", "Still loading this run's schema; try again in a moment.");
        return;
      }
      if (visibleTypes.length === 0) {
        notify("info", "Every relationship type is hidden; turn one on to expand.");
        return;
      }
      if (visibleLabels.length === 0) {
        notify("info", "Every node label is hidden; turn one on to expand.");
        return;
      }
      setBusy(true);
      try {
        const payload = await api.neighbours(runId, id, visibleTypes, visibleLabels, direction);
        if (runRef.current !== runId) return;
        // count against the graph including expands that finished but have not rendered yet, then move the ref on
        // at once so an overlapping expand does not count the same nodes again
        const merged = mergeGraph(graphRef.current, payload);
        const added = merged.addedNodes.length;
        graphRef.current = merged.graph;
        setGraph((g) => mergeGraph(g, payload).graph);
        setCollapsed((c) => (c.has(id) ? toggle(c, id) : c)); // what was added sits beside it, not inside
        if (payload.edges_truncated) notify("info", "Too many relationships among these nodes: some are not shown.");
        if (payload.truncated) notify("info", "Showing the first 50 neighbours of this node.");
        else if (added === 0 && !focus) notify("info", "No new neighbours to add.");
        if (focus) {
          reveal([id]);
          focusSoon(id);
        }
      } catch (e) {
        notify("error", (e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [runId, schema.data, visibleTypes, visibleLabels, notify, reveal, focusSoon],
  );

  const showDependents = useCallback(
    async (id: string) => {
      if (!runId) return;
      setBusy(true);
      try {
        const d = await api.dependents(runId, id);
        if (runRef.current !== runId) return;
        graphRef.current = mergeGraph(graphRef.current, d.graph).graph;
        setGraph((g) => mergeGraph(g, d.graph).graph);
        reveal([id, ...d.direct, ...d.two_hop]);
        setHiddenTypes((h) => (h.has("DEPENDS") ? toggle(h, "DEPENDS") : h));
        setHighlight({ centre: id, direct: d.direct, twoHop: d.two_hop });
        const found = `${d.direct.length} direct and ${d.two_hop.length} two-hop dependents.`;
        notify("info", d.complete === false ? `${found} This list may be incomplete: ${d.reason}.` : found);
      } catch (e) {
        notify("error", (e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [runId, notify, reveal],
  );

  // a job changed the graph files and Neo4j: drop every cached view of the run
  const refreshViews = useCallback(() => {
    for (const key of ["runs", "schema", "graph", "node", "kb-tree", "capabilities"]) {
      void qc.invalidateQueries({ queryKey: [key] });
    }
  }, [qc]);
  const onJobFinished = useCallback(
    (job: Job) => {
      refreshViews();
      if (job.status === "succeeded") notify("info", "The graph is updated.");
      if (job.status === "rolled_back") notify("info", "Rolled back: the graph is as before.");
    },
    [refreshViews, notify],
  );

  // the panel follows a job only while it is open: a job that ends while it is closed is seen here, when the
  // knowledge base stops updating (caps polls while it updates). A rollback is started and followed in the panel.
  const kbState = caps.data?.kb_state;
  const lastKbState = useRef(kbState);
  const uploadOpenRef = useRef(uploadOpen);
  uploadOpenRef.current = uploadOpen;
  useEffect(() => {
    const was = lastKbState.current;
    lastKbState.current = kbState;
    if (was !== "updating" || !kbState || kbState === "updating") return;
    refreshViews();
    if (!uploadOpenRef.current) {
      notify(
        kbState === "stale" ? "error" : "info",
        kbState === "stale" ? "An update stopped; open Upload to see why." : "The graph is updated.",
      );
    }
  }, [kbState, refreshViews, notify]);

  const runDepends = useCallback(async () => {
    try {
      const job = await uploads.depends();
      setUploadJob(job.job_id);
      setSelection(null);
      setUploadOpen(true);
      void qc.invalidateQueries({ queryKey: ["capabilities"] });
    } catch (e) {
      notify("error", (e as Error).message);
    }
  }, [qc, notify, setUploadJob]);

  const showOnGraph = useCallback(
    (docId: string) => {
      const run = caps.data?.run_id ?? runId;
      if (!run) return;
      selectRun(run);
      setUploadOpen(false);
      setToShow({ runId: run, docId });
    },
    [caps.data, runId, selectRun],
  );
  // once the upload's run is on screen: its schema says what to ask for, and its overview would reset the graph
  const runReady = !!schema.data && !!overview.data && !overview.isFetching;
  useEffect(() => {
    if (!toShow || toShow.runId !== runId || !runReady) return;
    setToShow(null);
    setSelection({ kind: "node", id: toShow.docId });
    void expand(toShow.docId, "both", true);
  }, [toShow, runId, runReady, expand]);

  const pickSearch = useCallback(
    (hit: SearchHit) => {
      setUploadOpen(false);
      setHighlight(null); // else an earlier dependents highlight would leave the result faded
      if (isNarrow()) setSidebarOpen(false); // the overlay would cover the result
      if (complete && graphRef.current.nodes.has(hit.node.id)) return goTo(hit.node.id); // its neighbours are here
      setGraph((g) => mergeGraph(g, { nodes: [hit.node], edges: [] }).graph);
      setSelection({ kind: "node", id: hit.node.id });
      void expand(hit.node.id, "both", true);
    },
    [expand, goTo, complete],
  );

  const exportPng = () => {
    const url = canvas.current?.png();
    if (!url) return;
    const a = document.createElement("a");
    a.href = url;
    a.download = `${runId ?? "graph"}.png`;
    a.click();
  };

  const reset = () => {
    if (!overview.data) return;
    loadOverview(overview.data);
    setCollapsed(new Set());
    setHiddenLabels(new Set(DEFAULT_HIDDEN_LABELS));
    setHiddenTypes(new Set());
    window.setTimeout(() => canvas.current?.relayout(), 0);
  };
  const setAllCollapsed = (ids: ReadonlySet<string>) => {
    setCollapsed(ids);
    window.setTimeout(() => canvas.current?.fit(), 0);
  };

  const combined = useMemo(() => [...view.meta.values()].reduce((n, m) => n + m.edges.length, 0), [view]);
  const shown = useMemo(() => countBy(view.visible), [view]);
  const total = (counts?: Record<string, number>) =>
    Object.values(counts ?? {}).reduce((a, b) => a + b, 0).toLocaleString();
  const meta = selection?.kind === "edge" ? view.meta.get(selection.id) : undefined;
  const selectedId = selection?.kind === "node" ? nearestVisible(selection.id, parents, view) : (selection?.id ?? null);
  const loadError = runs.error ?? schema.error ?? overview.error;
  const loading = runs.isLoading || overview.isLoading;
  const empty = graph.nodes.size === 0;

  return (
    <div className={`app ${selection || uploadOpen ? "has-details" : ""} ${sidebarOpen ? "sidebar-open" : ""}`}>
      <header className="topbar">
        <button
          type="button"
          className="icon menu"
          aria-label={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
          title={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
          aria-expanded={sidebarOpen}
          aria-controls="sidebar"
          onClick={() => setSidebarOpen((o) => !o)}
        >
          <span className="menu-icon" aria-hidden>
            <span />
            <span />
            <span />
          </span>
        </button>
        <h1 className="brand">Graph Explorer</h1>
        <div className="run-picker">
          <span className="muted small">Run</span>
          <Select
            label="Run"
            value={runId ?? ""}
            options={(runs.data ?? []).map((r) => ({ value: r.run_id, label: `${r.run_id} (${r.nodes.toLocaleString()} nodes)` }))}
            onChange={selectRun}
            placeholder={runs.isLoading ? "Loading…" : "No runs"}
            disabled={!runs.data?.length}
          />
        </div>
        <p className="stats muted small" aria-live="polite">
          <span className="num">{view.visible.nodes.size.toLocaleString()}</span> nodes,{" "}
          <span className="num">{view.visible.edges.size.toLocaleString()}</span> relationships on screen
          {combined > 0 && ` (+${combined.toLocaleString()} combined between clusters)`}
          {schema.data && ` · ${total(schema.data.labels)} and ${total(schema.data.types)} in this run`}
        </p>
        {canUpload && caps.data?.kb_state && (
          <span
            className={`kb-state kb-${caps.data.kb_state}`}
            title={
              caps.data.pending_sections
                ? `${caps.data.pending_sections} sections wait for the DEPENDS round`
                : `Knowledge base of run ${caps.data.run_id}`
            }
          >
            {KB_STATE[caps.data.kb_state]}
          </span>
        )}
        {canUpload && caps.data?.kb_state === "depends_pending" && (
          <button type="button" onClick={() => void runDepends()}>
            Run DEPENDS
          </button>
        )}
        {canUpload && (
          <button
            type="button"
            aria-expanded={uploadOpen}
            onClick={() => {
              setSelection(null);
              setUploadOpen((o) => !o);
            }}
          >
            Upload
          </button>
        )}
      </header>

      <nav id="sidebar" className="sidebar" aria-label="Search and filters" aria-hidden={!sidebarOpen}>
        {runId && <SearchBox runId={runId} onPick={pickSearch} />}
        {schema.data && (
          <FilterPanel
            labels={schema.data.labels}
            types={schema.data.types}
            shownLabels={shown.labels}
            shownTypes={shown.types}
            hiddenLabels={hiddenLabels}
            hiddenTypes={hiddenTypes}
            onToggleLabel={toggleLabel}
            onToggleType={(n) => setHiddenTypes((h) => toggle(h, n))}
          />
        )}
        <div className="panel-section help small muted">
          <p>Drag to pan, scroll to zoom, drag a node to move it.</p>
          <p>Click a node to see its relationships; double-click a document or section to collapse or expand it.</p>
        </div>
      </nav>
      {sidebarOpen && <div className="scrim" onClick={() => setSidebarOpen(false)} aria-hidden />}

      <main className="stage">
        <GraphCanvas
          ref={canvas}
          graph={graph}
          layout={layout}
          view={view}
          highlight={highlight}
          selectedId={selectedId}
          onSelectNode={(id) => {
            if (id) setUploadOpen(false);
            setSelection(id ? { kind: "node", id } : null);
            if (!id) setHighlight(null);
          }}
          onSelectEdge={selectEdge}
          onActivate={(id) => {
            if (clusters.has(id)) setCollapsed((c) => toggle(c, id));
            else void expand(id);
          }}
        />
        <Toolbar
          disabled={empty}
          layout={layout}
          onLayout={setLayout}
          onZoomIn={() => canvas.current?.zoom(1.25)}
          onZoomOut={() => canvas.current?.zoom(0.8)}
          onFit={() => canvas.current?.fit()}
          onRelayout={() => canvas.current?.relayout()}
          onCollapseAll={() => setAllCollapsed(new Set([...clusters].filter((id) => !parents.has(id))))}
          onExpandAll={() => setAllCollapsed(new Set())}
          onReset={reset}
          onExport={exportPng}
          onFullscreenRefused={() => notify("error", "The browser refused full screen.")}
        />
        {!sidebarOpen && schema.data && <Legend labels={visibleLabels} types={visibleTypes} />}
        {overview.data?.truncated && (
          <p className="banner">
            Large run: showing {overview.data.nodes.length.toLocaleString()} of{" "}
            {overview.data.total_nodes?.toLocaleString()} nodes. Search or expand to see more.
          </p>
        )}
        {overview.data?.edges_truncated && (
          <p className="banner">Too many relationships to show at once: some are left out.</p>
        )}
        {highlight && (
          <button type="button" className="banner banner-action" onClick={() => setHighlight(null)}>
            Clear dependents highlight
          </button>
        )}
        {(loading || loadError || (empty && !loading)) && (
          <div className="overlay" role="status">
            {loading && <p>Loading graph…</p>}
            {!loading && loadError && (
              <div className="error-box">
                <p>Could not load the graph.</p>
                <p className="small">{(loadError as Error).message}</p>
                <button type="button" onClick={() =>
                    void runs.refetch().then(() => {
                      if (schema.error) void schema.refetch();
                      if (overview.error) void overview.refetch();
                    })
                  }>
                  Retry
                </button>
              </div>
            )}
            {!loading && !loadError && empty && <p className="muted">No nodes in this run.</p>}
          </div>
        )}
        <div className="notices" aria-live="assertive">
          {notices.map((n) => (
            <p key={n.id} className={`notice notice-${n.kind}`}>
              {n.text}
            </p>
          ))}
        </div>
      </main>

      {uploadOpen && caps.data && (
        <UploadPanel
          caps={caps.data}
          jobId={uploadJob || null}
          onJobId={setUploadJob}
          onFinished={onJobFinished}
          onShow={showOnGraph}
          onClose={() => setUploadOpen(false)}
        />
      )}

      {!uploadOpen && selection && runId && (
        <DetailsPanel
          runId={runId}
          selection={selection}
          graph={graph}
          meta={meta}
          busy={busy}
          cluster={clusters.has(selection.id) ? (collapsed.has(selection.id) ? "collapsed" : "open") : null}
          onToggleCluster={(id) => setCollapsed((c) => toggle(c, id))}
          onSelectEdge={selectEdge}
          onExpand={(id, dir) => void expand(id, dir)}
          dependsPending={caps.data?.run_id === runId && caps.data?.kb_state !== "in_sync"}
          onDependents={(id) => void showDependents(id)}
          onRemove={(id) => {
            // a collapsed node takes its cluster with it, or the contents would spill out
            const inside = [...view.foldedInto].filter(([, into]) => into === id).map(([n]) => n);
            setGraph((g) => removeNodes(g, [id, ...inside]));
            setSelection(null);
          }}
          onSelectNode={goTo}
          onClose={() => setSelection(null)}
        />
      )}
    </div>
  );
}

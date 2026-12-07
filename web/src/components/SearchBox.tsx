import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { SearchHit } from "../api/types";
import { labelColor } from "../graph/style";

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

interface Props {
  runId: string;
  onPick(hit: SearchHit): void;
}

export function SearchBox({ runId, onPick }: Props) {
  const [text, setText] = useState("");
  const q = useDebounced(text.trim(), 300);
  const enabled = q.length >= 2;
  const { data, isFetching, error } = useQuery({
    queryKey: ["search", runId, q],
    queryFn: ({ signal }) => api.search(runId, q, signal),
    enabled,
    staleTime: 60_000,
  });

  return (
    <div className="panel-section search">
      <label htmlFor="search" className="section-title">
        Search
      </label>
      <input
        id="search"
        type="search"
        placeholder="Heading, id or text…"
        value={text}
        onChange={(e) => setText(e.target.value)}
        autoComplete="off"
        spellCheck={false}
      />
      {enabled && (
        <div className="search-results" aria-live="polite">
          {isFetching && <p className="muted small">Searching…</p>}
          {error && <p className="error small">{(error as Error).message}</p>}
          {data && data.length === 0 && !isFetching && <p className="muted small">No match</p>}
          <ul>
            {data?.map((hit) => (
              <li key={hit.node.id}>
                <button type="button" className="result" onClick={() => onPick(hit)} title={hit.node.id}>
                  <span className="dot" style={{ background: labelColor(hit.node.label) }} aria-hidden />
                  <span className="result-text">
                    <span className="result-title">{hit.node.title}</span>
                    <span className="result-sub">
                      {hit.node.heading_path.slice(0, -1).join(" › ") || hit.node.label}
                      {hit.matched === "text" ? " · in text" : ""}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

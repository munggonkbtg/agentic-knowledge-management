import type { Job } from "../api/uploads";

function Counts({ before, after }: { before: Record<string, number>; after: Record<string, number> }) {
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
  return (
    <table className="counts">
      <thead>
        <tr>
          <th />
          <th>Before</th>
          <th>After</th>
        </tr>
      </thead>
      <tbody>
        {keys.map((k) => {
          const d = (after[k] ?? 0) - (before[k] ?? 0);
          return (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>{(before[k] ?? 0).toLocaleString()}</td>
              <td>
                {(after[k] ?? 0).toLocaleString()}
                {d !== 0 && <span className={d > 0 ? "up" : "down"}> {d > 0 ? `+${d}` : d}</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

interface Props {
  job: Job;
  busy: boolean;
  onShow(docId: string): void;
  onRetry(): void;
  onRollback(): void;
  onNew(): void;
}

/** What a finished (or stopped) job did, and what can be done next. */
export function ResultView({ job, busy, onShow, onRetry, onRollback, onNew }: Props) {
  const d = job.diff;
  const ch = d?.changes;
  const warnings = job.plan?.warnings ?? [];
  const docs = [...(ch?.documents_added ?? []), ...(ch?.documents_changed ?? [])];
  return (
    <div className="job-result">
      {job.status === "succeeded" && <p className="ok">Done: the graph has the changes.</p>}
      {job.status === "rolled_back" && <p className="muted">Rolled back: docs/ and the graph are as before this job.</p>}
      {job.status === "cancelled" && <p className="muted">Cancelled before anything changed.</p>}
      {job.status !== "failed" && job.error && (
        <p className="error small" role="alert">
          {job.error}
        </p>
      )}
      {job.status === "failed" && (
        <div className="error-box">
          <p>Stopped at {job.step}.</p>
          <p className="small">{job.error}</p>
          <p className="small muted">
            {job.retryable ? "This may pass on a second try." : "A check failed: look at the error before retrying."}
          </p>
        </div>
      )}

      {ch && (
        <section>
          <h3>Changes</h3>
          <ul className="plain small">
            <li>
              {ch.documents_added.length} documents added, {ch.documents_changed.length} updated
              {ch.documents_removed.length > 0 && `, ${ch.documents_removed.length} deleted`}
            </li>
            <li>
              {ch.sections_added.length} sections added, {ch.sections_changed.length} changed,{" "}
              {ch.sections_removed.length} removed
            </li>
          </ul>
        </section>
      )}
      {d?.nodes && (
        <section>
          <h3>Nodes</h3>
          <Counts before={d.nodes.before} after={d.nodes.after} />
        </section>
      )}
      {d?.edges && (
        <section>
          <h3>Relationships</h3>
          <Counts before={d.edges.before} after={d.edges.after} />
        </section>
      )}
      {d?.depends_after && (
        <section>
          <h3>DEPENDS</h3>
          <Counts before={d.depends_before ?? {}} after={d.depends_after} />
          {d.llm?.total && (
            <p className="small muted">
              {d.llm.total.calls} LLM calls, {d.llm.total.cache_hits} from the cache, {d.llm.total.new_calls} new
            </p>
          )}
        </section>
      )}
      {warnings.length > 0 && (
        <section>
          <h3>Warnings</h3>
          <ul className="plain small">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
      )}

      <div className="actions">
        {job.status === "succeeded" && docs.length > 0 && (
          <button type="button" className="primary" onClick={() => onShow(docs[0])}>
            View on graph
          </button>
        )}
        {job.status === "failed" && (
          <button type="button" className="primary" disabled={busy} onClick={onRetry}>
            Retry
          </button>
        )}
        {(job.status === "succeeded" || job.status === "failed") && (
          <button type="button" disabled={busy} onClick={onRollback}>
            Roll back
          </button>
        )}
        {job.status !== "failed" && (
          <button type="button" onClick={onNew}>
            New upload
          </button>
        )}
      </div>
    </div>
  );
}

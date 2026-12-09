import type { Job } from "../api/uploads";

/** G4's checkpoint stopped the DEPENDS round (exit code 4): show what was measured; a person loads or rolls back. */
export function DecisionView({ job, busy, onDecide }: { job: Job; busy: boolean; onDecide(c: "load" | "rollback"): void }) {
  const d = job.decision;
  return (
    <div className="decision">
      <p>
        Few cross-document dependencies were found. The graph still has the old ones until you choose.
      </p>
      {d && (
        <dl className="props">
          <div className="prop">
            <dt>per section</dt>
            <dd>
              <strong>{d.edges_per_section ?? "?"}</strong> (threshold {d.threshold})
            </dd>
          </div>
          <div className="prop">
            <dt>edges</dt>
            <dd>
              {d.edges ?? "?"} over {d.sections ?? "?"} sections
            </dd>
          </div>
        </dl>
      )}
      <div className="actions">
        <button type="button" className="primary" disabled={busy} onClick={() => onDecide("load")}>
          Load anyway
        </button>
        <button type="button" disabled={busy} onClick={() => onDecide("rollback")}>
          Roll back
        </button>
      </div>
    </div>
  );
}

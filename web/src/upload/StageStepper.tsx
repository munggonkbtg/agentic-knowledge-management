import { SHOWN_STEPS, stepStates, type Job } from "../api/uploads";

const MARK = { done: "✓", active: "", failed: "!", waiting: "?", pending: "" } as const;

/** The steps of a running (or stopped) job, one row each, with the current stage's call count when it has one. */
export function StageStepper({ job }: { job: Job }) {
  const states = stepStates(job);
  const progress = job.progress;
  return (
    <ol className="stepper" aria-label="Progress">
      {SHOWN_STEPS[job.kind].map(({ step, label }, i) => {
        const state = states[i];
        const record = [...job.stages].reverse().find((s) => s.stage === step && s.exit_code === 0);
        const counting = state === "active" && progress?.stage === step && progress.total;
        return (
          <li key={step} className={`step step-${state}`} aria-current={state === "active" ? "step" : undefined}>
            <span className="step-mark" aria-hidden>
              {MARK[state]}
            </span>
            <span className="step-label">{label}</span>
            <span className="step-note muted small">
              {counting
                ? `${progress.done ?? 0} / ${progress.total}`
                : state === "done" && record
                  ? `${record.seconds.toFixed(1)} s`
                  : state === "waiting"
                    ? "waiting for you"
                    : state === "failed"
                      ? "failed"
                      : ""}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

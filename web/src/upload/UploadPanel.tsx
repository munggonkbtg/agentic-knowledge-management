import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  blockedKinds,
  defaultDest,
  folders as folderList,
  putFile,
  reviewKey,
  RUNNING,
  uploads,
  type Capabilities,
  type Job,
  type JobStatus,
  type UploadAs,
} from "../api/uploads";
import { Icon } from "../components/Icon";
import { DecisionView } from "./DecisionView";
import { DeletePages } from "./DeletePages";
import { FileTable } from "./FileTable";
import { ResultView } from "./ResultView";
import { StageStepper } from "./StageStepper";

interface Props {
  caps: Capabilities;
  jobId: string | null;
  onJobId(id: string | null): void;
  onFinished(job: Job): void; // a job ended in a state that changed the graph (refresh the views)
  onShow(docId: string): void;
  onClose(): void;
}

const STEP_TITLE: Record<JobStatus, string> = {
  draft: "Step 2 of 4: review",
  planned: "Step 2 of 4: review",
  queued: "Step 3 of 4: processing",
  running: "Step 3 of 4: processing",
  needs_decision: "Decision needed",
  failed: "Step 4 of 4: result",
  succeeded: "Step 4 of 4: result",
  cancelled: "Step 4 of 4: result",
  rolled_back: "Step 4 of 4: result",
};

/** Upload documents: pick files → review (type and path for each, then a dry-run plan) → processing → result. */
export function UploadPanel({ caps, jobId, onJobId, onFinished, onShow, onClose }: Props) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState<{ name: string; reason: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Record<string, number>>({});
  const [dragging, setDragging] = useState(false);
  const [reason, setReason] = useState("");
  const input = useRef<HTMLInputElement>(null);
  // the status a job had when this panel started work on it in the background (rollback, retry, decision): the
  // server may keep that status until the work ends, so poll until it changes
  // (status and error: a refusal inside the server's worker leaves the status and writes an error, QA-002)
  const [following, setFollowing] = useState<{ status: JobStatus; error: string | null } | null>(null);

  const tree = useQuery({ queryKey: ["kb-tree"], queryFn: uploads.tree, staleTime: 30_000 });
  const job = useQuery({
    queryKey: ["upload-job", jobId],
    queryFn: () => uploads.job(jobId!),
    enabled: !!jobId,
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      return status && (RUNNING.has(status) || status === following?.status) ? 2000 : false;
    },
  });
  const j = job.data;
  const folders = useMemo(() => folderList(tree.data ?? []), [tree.data]);

  // tell the app once when a job this panel follows finishes in a state that changed (or restored) the graph
  const last = useRef<JobStatus | null>(null);
  useEffect(() => {
    if (!j) return;
    const was = last.current;
    last.current = j.status;
    const changed = j.status === "succeeded" || j.status === "rolled_back" || j.status === "needs_decision";
    if (was && was !== j.status && changed) onFinished(j);
    if (following && (j.status !== following.status || (j.error ?? null) !== following.error)) setFollowing(null);
  }, [j, onFinished, following]);

  useEffect(() => {
    if (job.error && (job.error as { status?: number }).status === 404) onJobId(null); // job folder gone
  }, [job.error, onJobId]);

  const act = async (fn: () => Promise<unknown>, follow = false): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      if (follow && j) setFollowing({ status: j.status, error: j.error ?? null });
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      // refetch first: a drop in between would number its files from the stale job and replace the ones just sent
      await qc.invalidateQueries({ queryKey: ["upload-job"] });
      await qc.invalidateQueries({ queryKey: ["capabilities"] });
      setBusy(false);
    }
  };

  const addFiles = (list: FileList | File[]) => {
    if (busy) return; // a second batch would reuse the first one's file ids and replace its files
    setRefused([]);
    return act(async () => {
      const files = [...list];
      if (files.length === 0) return;
      const max = caps.limits?.max_files ?? 50;
      const current = j && (j.status === "draft" || j.status === "planned") ? j : null;
      if ((current?.files.length ?? 0) + files.length > max) throw new Error(`A job holds at most ${max} files.`);
      const target = current ?? (await uploads.create());
      if (!current) onJobId(target.job_id);
      let n = Math.max(0, ...target.files.map((f) => Number(f.file_id.replace(/\D/g, "")) || 0));
      // one by one: a refused file (too large, not UTF-8, empty) is listed by name and the others are still added
      const out: { name: string; reason: string }[] = [];
      for (const file of files) {
        const fileId = `f${String(++n).padStart(3, "0")}`;
        setProgress((p) => ({ ...p, [fileId]: 0 }));
        try {
          await putFile(target.job_id, fileId, file, (x) => setProgress((p) => ({ ...p, [fileId]: x })));
          await uploads.updateFile(target.job_id, fileId, { dest_path: defaultDest(file.name, tree.data ?? []) });
        } catch (e) {
          out.push({ name: file.name, reason: (e as Error).message });
        } finally {
          setProgress((p) => ({ ...p, [fileId]: 1 }));
        }
      }
      setRefused(out);
    });
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void addFiles(e.dataTransfer.files);
  };

  const editable = !!j && (j.status === "draft" || j.status === "planned");
  const deletes = j?.deletes ?? [];
  const ready = editable && j.files.length + deletes.length > 0 && j.files.every((f) => f.upload_as && f.dest_path);
  const plan = j?.status === "planned" ? j.plan : null;
  const reviews = plan?.reviews ?? [];
  const shown = new Set(reviews.map((r) => r.text)); // reviews are warnings too: list each once
  const committable = !!plan && (plan.files.some((f) => !f.unchanged) || (plan.deletes?.length ?? 0) > 0);

  // A delete needs a job; the first one starts it
  const addDelete = (entry: { dest_path: string; reason: string; replaced_by?: string }) =>
    act(async () => {
      const target = editable ? j : await uploads.create();
      if (!editable) onJobId(target.job_id);
      await uploads.addDelete(target.job_id, entry);
    });
  const deletePages = (
    <DeletePages
      deletes={deletes}
      previews={plan?.deletes ?? null}
      tree={tree.data ?? []}
      added={j?.files.flatMap((f) => (f.dest_path ? [f.dest_path] : [])) ?? []}
      disabled={busy}
      onAdd={addDelete}
      onRemove={(p) => j && void act(() => uploads.removeDelete(j.job_id, p))}
    />
  );
  // the server refuses to commit these (org rule: no secrets or personal data in the graph); QA-025
  const flagged = j?.files.filter((f) => blockedKinds(f).length > 0) ?? [];

  const dropZone = (
    <div
      className={`dropzone ${dragging ? "dragging" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <p>Drop Markdown files here</p>
      <button type="button" disabled={busy} onClick={() => input.current?.click()}>
        Choose files
      </button>
      <input
        ref={input}
        type="file"
        accept=".md,.markdown,text/markdown"
        multiple
        hidden
        onChange={(e) => {
          if (e.target.files) void addFiles(e.target.files);
          e.target.value = "";
        }}
      />
      {caps.limits && (
        <p className="small muted">
          Up to {caps.limits.max_files} files, {caps.limits.max_file_mb} MB each
        </p>
      )}
    </div>
  );

  return (
    <aside className="details upload-panel" aria-label="Upload documents">
      <button type="button" className="icon close" aria-label="Close upload" onClick={onClose}>
        <Icon name="close" />
      </button>
      <header className="details-head">
        <span className="chip">{j ? STEP_TITLE[j.status] : "Step 1 of 4: choose files"}</span>
        <h2>Upload documents</h2>
        <p className="crumbs">
          into run {caps.run_id}, {j ? `job ${j.job_id}` : "new job"}
        </p>
      </header>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {refused.length > 0 && (
        <div className="error" role="alert">
          <p>{refused.length === 1 ? "This file was not added:" : `These ${refused.length} files were not added:`}</p>
          <ul className="plain small">
            {refused.map((r, i) => (
              <li key={`${r.name}-${i}`}>
                <strong>{r.name}</strong>: {r.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {!j && !job.isLoading && (
        <>
          {dropZone}
          {deletePages}
        </>
      )}
      {job.isLoading && <p className="muted">Loading…</p>}

      {editable && (
        <>
          <FileTable
            files={j.files}
            previews={plan?.files ?? null}
            tree={tree.data ?? []}
            folders={folders}
            docsDir={caps.docs_dir ?? "docs"}
            progress={progress}
            disabled={busy}
            onChange={(id, change: { upload_as?: UploadAs; dest_path?: string; base_version?: number }) =>
              void act(() => uploads.updateFile(j.job_id, id, change))
            }
            onRemove={(id) => void act(() => uploads.removeFile(j.job_id, id))}
            onOverride={(id, reason) => void act(() => uploads.overrideFile(j.job_id, id, reason))}
          />
          {dropZone}
          {deletePages}
          {plan && (
            <section className="plan">
              <h3>Plan</h3>
              <ul className="plain small">
                <li>
                  {plan.documents_new.length} new, {plan.documents_updated.length} updated
                  {(plan.deletes?.length ?? 0) > 0 && `, ${plan.deletes!.length} deleted`} documents
                </li>
                <li>
                  {plan.sections.added.length} sections added, {plan.sections.changed.length} changed,{" "}
                  {plan.sections.removed.length} removed
                </li>
                {plan.sections.changed.length + plan.sections.removed.length > 0 && (
                  <li>Their DEPENDS edges are dropped until the next DEPENDS round.</li>
                )}
                {plan.warnings.filter((w) => !shown.has(w)).map((w) => (
                  <li key={w} className="warn">
                    {w}
                  </li>
                ))}
              </ul>
              {plan.newly_broken_links.length > 0 && (
                <details className="small">
                  <summary>{plan.newly_broken_links.length} links of other pages break or change target</summary>
                  <ul className="plain">
                    {plan.newly_broken_links.map((k, i) => (
                      <li key={`${k.doc_id}-${k.href}-${i}`}>
                        {k.doc_id}: <code>{k.href}</code> {k.reason}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              {reviews.length > 0 && (
                <div className="warn small" role="group" aria-label="Confirm before upload">
                  <p>Read these before you upload:</p>
                  <ul>
                    {reviews.map((r) => (
                      <li key={reviewKey(r)}>{r.text}</li>
                    ))}
                  </ul>
                  <label className="field">
                    <span>Why it is all right to go ahead</span>
                    <input type="text" value={reason} maxLength={2000} disabled={busy} onChange={(e) => setReason(e.target.value)} />
                  </label>
                </div>
              )}
            </section>
          )}
          <div className="actions">
            {!plan && (
              <button type="button" className="primary" disabled={!ready || busy} onClick={() => void act(async () => (setReason(""), await uploads.plan(j.job_id)))}>
                Check
              </button>
            )}
            {plan && (
              <button
                type="button"
                className="primary"
                disabled={!committable || busy || flagged.length > 0 || (reviews.length > 0 && !reason.trim())}
                title={flagged.length > 0 ? "A flagged file has no override" : undefined}
                onClick={() =>
                  void act(() =>
                    uploads.commit(
                      j.job_id,
                      reviews.length > 0 ? { reason: reason.trim(), reviews: reviews.map(reviewKey) } : undefined,
                    ),
                  )
                }
              >
                Upload
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(async () => (await uploads.cancel(j.job_id), onJobId(null)))}
            >
              Cancel
            </button>
          </div>
          {!ready && j.files.length > 0 && <p className="small muted">Choose a type for every file.</p>}
          {plan && flagged.length > 0 && (
            <p className="warn small" role="status">
              Upload is off: {flagged.map((f) => `${f.filename} (${blockedKinds(f).join(", ")})`).join("; ")} may hold
              secrets or personal data. Remove it, or override it with a reason in the file row, then Check again.
            </p>
          )}
          {plan && error && (
            // a visual repeat next to the Upload button; the copy at the top is the one announced
            <p className="error small">
              {error}
            </p>
          )}
        </>
      )}

      {j && (RUNNING.has(j.status) || j.status === "failed" || j.status === "needs_decision") && <StageStepper job={j} />}
      {j && RUNNING.has(j.status) && (
        <p className="small muted">You can close this panel; the job keeps running on the server.</p>
      )}

      {j?.status === "needs_decision" && (
        <DecisionView job={j} busy={busy} onDecide={(c) => void act(() => uploads.decide(j.job_id, c), true)} />
      )}

      {j && ["succeeded", "failed", "cancelled", "rolled_back"].includes(j.status) && (
        <ResultView
          job={j}
          busy={busy}
          onShow={onShow}
          onRetry={() => void act(() => uploads.retry(j.job_id), true)}
          onRollback={() => {
            if (window.confirm("Roll back this job? docs/ and the graph go back to how they were before it.")) {
              void act(() => uploads.rollback(j.job_id), true);
            }
          }}
          onNew={() => onJobId(null)}
        />
      )}
    </aside>
  );
}

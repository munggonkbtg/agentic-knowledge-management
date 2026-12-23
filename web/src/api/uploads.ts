/** Upload API: types mirror src/depgraph/upload (jobs.py, plan.py); change both together. */
import { ApiError, buildUrl, errorMessage, get, parse } from "./client";

export type UploadAs = "new_knowledge" | "existing_knowledge_update";
export type JobStatus =
  | "draft"
  | "planned"
  | "queued"
  | "running"
  | "needs_decision"
  | "failed"
  | "succeeded"
  | "cancelled"
  | "rolled_back";
export type KbState = "in_sync" | "updating" | "depends_pending" | "stale";

export interface Capabilities {
  max_nodes: number; // the largest `limit` this server accepts
  uploads: boolean;
  limits: { max_file_mb: number; max_files: number; max_job_mb: number } | null;
  kb_state: KbState | null;
  pending_sections: number;
  run_id: string | null;
  docs_dir: string | null; // the dataset's documents folder; upload paths are under it
}

export interface KbDoc {
  path: string;
  doc_id: string;
  title: string | null;
  sha256: string;
  version: number | null;
}

export interface JobFile {
  file_id: string;
  filename: string;
  size: number;
  sha256: string;
  sensitive: Record<string, number>;
  upload_as: UploadAs | null;
  dest_path: string | null;
  base_version?: number | null; // the version it was edited from
  note: string | null;
  matches?: Match[]; // absent in jobs made by older versions
  override?: { kinds: string[]; reason: string; at: string } | null; // absent in older jobs
}

/** Kinds the scan flagged that no person has overridden: the server refuses to commit the file while any are left. */
export function blockedKinds(f: Pick<JobFile, "sensitive" | "override">): string[] {
  const ok = new Set(f.override?.kinds ?? []);
  return Object.keys(f.sensitive)
    .filter((k) => !ok.has(k))
    .sort();
}

/** A current document the file probably updates (upload/match.py): a suggestion, never applied by itself. */
export interface Match {
  path: string;
  level: "likely" | "possible";
  reasons: ("same_name" | "similar_name" | "same_title" | "same_headings")[];
  name_ratio: number | null;
  headings_shared: [number, number] | null;
}

/** `similar file name 0.957, same title, 5/6 headings` */
export function matchReasons(m: Match): string {
  const words = {
    same_name: "same file name",
    similar_name: `similar file name ${m.name_ratio}`,
    same_title: "same title",
    same_headings: m.headings_shared ? `${m.headings_shared[0]}/${m.headings_shared[1]} headings` : "",
  };
  return m.reasons.map((r) => words[r]).join(", ");
}

export interface SectionDiff {
  added: string[];
  changed: string[];
  removed: string[];
}

export interface FilePreview {
  file_id: string;
  dest_path: string;
  doc_id: string;
  title: string | null;
  upload_as: UploadAs;
  detected_as: string;
  unchanged: boolean;
  in_scope: boolean;
  sections: SectionDiff;
  links_resolved: number;
  links_unresolved: { href: string }[];
  warnings: string[];
}

/** A page this job removes from docs/. */
export interface DeleteEntry {
  dest_path: string;
  reason: string;
  replaced_by: string | null;
}

export interface DeletePreview extends DeleteEntry {
  doc_id: string;
  title: string | null;
  sections_removed: string[];
  links_broken: { doc_id: string; href: string }[];
  depends_dropped: number;
  related_dropped: number;
}

/** Something a person confirms, with a reason, before commit (upload/review.py). */
export interface Review {
  rule: string;
  file_id: string | null;
  text: string; // also one of the plan's warnings
}

/** What the commit sends back: it names what this page showed, so a plan another tab made is refused. */
export const reviewKey = (r: Review) => `${r.file_id ?? "job"}:${r.rule}`;

export interface Plan {
  documents_new: string[];
  documents_updated: string[];
  sections: SectionDiff;
  newly_resolved_links: unknown[];
  newly_broken_links: { doc_id: string; href: string; reason: string | null }[];
  warnings: string[];
  files: FilePreview[];
  deletes?: DeletePreview[]; // absent in older plans
  reviews?: Review[]; // absent in older plans
}

export interface StageRecord {
  stage: string;
  exit_code: number;
  seconds: number;
  error: string | null;
}

export interface UploadDiff {
  nodes?: { before: Record<string, number>; after: Record<string, number> };
  edges?: { before: Record<string, number>; after: Record<string, number> };
  changes?: {
    documents_added: string[];
    documents_changed: string[];
    documents_removed: string[];
    sections_added: string[];
    sections_changed: string[];
    sections_removed: string[];
  };
  depends_dropped?: Record<string, number>;
  depends_before?: Record<string, number>;
  depends_after?: Record<string, number>;
  llm?: { total?: { calls: number; cache_hits: number; new_calls: number } };
}

export interface Decision {
  reason: string;
  edges_per_section: number | null;
  threshold: number;
  edges: number | null;
  sections: number | null;
  choice?: string;
}

export interface Job {
  job_id: string;
  kind: "upload" | "depends" | "purge";
  status: JobStatus;
  step: string | null;
  created_at: string;
  updated_at: string;
  run_id: string;
  files: JobFile[];
  deletes?: DeleteEntry[];
  plan: Plan | null;
  stages: StageRecord[];
  progress: { stage: string; done: number | null; total: number | null } | null;
  diff: UploadDiff | null;
  decision: Decision | null;
  error: string | null;
  retryable: boolean;
  committed: boolean;
}

/** POST / PATCH / DELETE with an optional JSON body. */
export async function send<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return parse<T>(res);
}

/** PUT one file as the raw body; XMLHttpRequest because fetch reports no upload progress. */
export function putFile(
  jobId: string,
  fileId: string,
  file: Blob & { name: string },
  onProgress?: (fraction: number) => void,
): Promise<JobFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", buildUrl(`/api/uploads/${encodeURIComponent(jobId)}/files/${fileId}`, { filename: file.name }));
    xhr.setRequestHeader("Content-Type", "text/markdown");
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let body: { detail?: unknown } | null = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as unknown as JobFile);
      else {
        reject(new ApiError(xhr.status, errorMessage(body, `HTTP ${xhr.status}`)));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "the server could not be reached"));
    xhr.send(file);
  });
}

const job = (id: string) => `/api/uploads/${encodeURIComponent(id)}`;

export const uploads = {
  capabilities: () => get<Capabilities>("/api/capabilities"),
  tree: () => get<KbDoc[]>("/api/kb/tree"),
  job: (id: string) => get<Job>(job(id)),
  create: () => send<Job>("POST", "/api/uploads"),
  updateFile: (id: string, fileId: string, body: { upload_as?: UploadAs; dest_path?: string; note?: string; base_version?: number }) =>
    send<JobFile>("PATCH", `${job(id)}/files/${fileId}`, body),
  removeFile: (id: string, fileId: string) => send<Job>("DELETE", `${job(id)}/files/${fileId}`),
  overrideFile: (id: string, fileId: string, reason: string) =>
    send<JobFile>("POST", `${job(id)}/files/${fileId}/override`, { reason }),
  addDelete: (id: string, body: { dest_path: string; reason: string; replaced_by?: string }) =>
    send<Job>("POST", `${job(id)}/deletes`, body),
  removeDelete: (id: string, path: string) => send<Job>("DELETE", `${job(id)}/deletes?path=${encodeURIComponent(path)}`),
  plan: (id: string) => send<Job>("POST", `${job(id)}/plan`),
  commit: (id: string, confirm?: { reason: string; reviews: string[] }) => send<Job>("POST", `${job(id)}/commit`, confirm),
  cancel: (id: string) => send<Job>("POST", `${job(id)}/cancel`),
  retry: (id: string) => send<Job>("POST", `${job(id)}/retry`),
  rollback: (id: string) => send<Job>("POST", `${job(id)}/rollback`),
  decide: (id: string, choice: "load" | "rollback") => send<Job>("POST", `${job(id)}/decision`, { choice }),
  depends: () => send<Job>("POST", "/api/kb/depends"),
};

// ---------------------------------------------------------------- helpers the panel uses (tested)

/** The steps the stepper shows, per job kind; the service's own steps that are not shown fold into a neighbour. */
export const SHOWN_STEPS: Record<Job["kind"], { step: string; label: string }[]> = {
  upload: [
    { step: "commit", label: "Save files" },
    { step: "g0", label: "Read documents" },
    { step: "g1", label: "Build structure" },
    { step: "g2", label: "Embeddings" },
    { step: "g5", label: "Load graph" },
  ],
  depends: [
    { step: "g3", label: "Within documents" },
    { step: "g4", label: "Across documents" },
    { step: "g5", label: "Load graph" },
  ],
  purge: [
    { step: "purge", label: "Remove copies" },
    { step: "g1", label: "Build structure" },
    { step: "g5", label: "Load graph" },
  ],
};
const ALL_STEPS: Record<Job["kind"], string[]> = {
  upload: ["commit", "g0", "g1", "g2", "prune", "g5", "finish"],
  depends: ["g3", "g4", "g5", "finish"],
  purge: ["purge", "g1", "g5", "finish"],
};

export type StepState = "done" | "active" | "failed" | "waiting" | "pending";

/** The state of each shown step for a job (status + current step). */
export function stepStates(j: Pick<Job, "kind" | "status" | "step">): StepState[] {
  const all = ALL_STEPS[j.kind];
  const shown = SHOWN_STEPS[j.kind];
  if (j.status === "succeeded") return shown.map(() => "done");
  if (j.status === "queued" || j.status === "draft" || j.status === "planned") return shown.map(() => "pending");
  const at = j.step ? all.indexOf(j.step) : -1;
  const states: StepState[] = shown.map(({ step }) => {
    const i = all.indexOf(step);
    if (at < 0 || i > at) return "pending";
    if (i < at) return "done";
    if (j.status === "failed") return "failed";
    if (j.status === "needs_decision") return "waiting";
    return "active";
  });
  // failed in a step the stepper does not show (prune, finish): mark the next shown one, else the last. Not when no
  // known step ran (could not start, or a rollback failed): the error text says what happened
  if (j.status === "failed" && at >= 0 && !states.includes("failed")) {
    const next = states.indexOf("pending");
    states[next < 0 ? states.length - 1 : next] = "failed";
  }
  return states;
}

/** Where a picked file goes by default: the existing document with that file name (an update), else docs/<name>. */
export function defaultDest(filename: string, tree: readonly KbDoc[]): string {
  const same = tree.filter((d) => d.path.split("/").pop()?.toLowerCase() === filename.toLowerCase());
  return same.length === 1 ? same[0].path : filename;
}

/** What the path field sends: no leading `/` (the field already shows docs/), and a folder (`guide/`, as the
 * suggestions list it) gets the file's own name. */
export function destFromInput(value: string, filename: string): string {
  const v = value.replace(/^\/+/, "");
  return value.endsWith("/") ? v + filename : v;
}

/** Folders in docs/ (for the destination suggestions). */
export function folders(tree: readonly KbDoc[]): string[] {
  const out = new Set<string>();
  for (const d of tree) {
    const parts = d.path.split("/").slice(0, -1);
    for (let i = 1; i <= parts.length; i++) out.add(parts.slice(0, i).join("/"));
  }
  return [...out].sort();
}

export const RUNNING: ReadonlySet<JobStatus> = new Set(["queued", "running"]);

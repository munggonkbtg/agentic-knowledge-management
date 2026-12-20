import { useId, useState } from "react";
import { Icon } from "../components/Icon";
import { Select } from "../components/Select";
import { blockedKinds, destFromInput, matchReasons, type FilePreview, type JobFile, type KbDoc, type UploadAs } from "../api/uploads";

const TYPES: { value: UploadAs; label: string }[] = [
  { value: "new_knowledge", label: "New document" },
  { value: "existing_knowledge_update", label: "Update of a document" },
];
const DETECTED: Record<string, string> = {
  new_knowledge: "new document",
  existing_knowledge_update: "update of a document",
};

function size(n: number): string {
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}

interface Props {
  files: JobFile[];
  previews: FilePreview[] | null;
  tree: readonly KbDoc[];
  folders: readonly string[];
  docsDir: string;
  progress: Record<string, number>;
  disabled: boolean;
  onChange(fileId: string, change: { upload_as?: UploadAs; dest_path?: string; base_version?: number }): void;
  onRemove(fileId: string): void;
  onOverride(fileId: string, reason: string): void;
}

/** A flagged file: the kinds found, and a reason field for a person who checked they are false alarms. */
function Flagged({ f, disabled, onOverride }: { f: JobFile; disabled: boolean; onOverride(reason: string): void }) {
  const [reason, setReason] = useState("");
  const blocked = blockedKinds(f);
  if (blocked.length === 0) {
    return (
      <p className="small muted">
        Flagged ({Object.keys(f.sensitive).join(", ")}), overridden by a person: {f.override?.reason}
      </p>
    );
  }
  return (
    <div className="warn small">
      <p>Looks like it holds {blocked.join(", ")}: remove it, or if it is a false alarm say why and override.</p>
      <label className="field">
        <span className="small muted">Why it is not a secret or personal data</span>
        <input type="text" value={reason} disabled={disabled} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="button" disabled={disabled || !reason.trim()} onClick={() => onOverride(reason.trim())}>
        Override
      </button>
    </div>
  );
}

/** One row per file: the type (required, never preset), where it goes in docs/, and what the plan found. */
export function FileTable({
  files,
  previews,
  tree,
  folders,
  docsDir,
  progress,
  disabled,
  onChange,
  onRemove,
  onOverride,
}: Props) {
  const listId = useId();
  return (
    <div className="file-table">
      <datalist id={listId}>
        {tree.map((d) => (
          <option key={d.path} value={d.path} />
        ))}
        {folders.map((f) => (
          <option key={f} value={`${f}/`} />
        ))}
      </datalist>
      {files.map((f) => {
        const p = previews?.find((x) => x.file_id === f.file_id);
        const mismatch = p && p.detected_as !== p.upload_as && DETECTED[p.detected_as];
        // hidden once the uploader chose an update target; only their click sets it
        // version 1 is the only one it can come from; after that the uploader says which
        const current = f.upload_as === "existing_knowledge_update" ? (tree.find((d) => d.path === f.dest_path)?.version ?? 1) : 1;
        const matches = f.upload_as === "existing_knowledge_update" ? [] : (f.matches ?? []);
        return (
          <div key={f.file_id} className="file-row">
            <div className="file-head">
              <span className="file-name" title={f.filename}>
                {f.filename}
              </span>
              <span className="muted small">{size(f.size)}</span>
              <button
                type="button"
                className="icon"
                aria-label={`Remove ${f.filename}`}
                title="Remove"
                disabled={disabled}
                onClick={() => onRemove(f.file_id)}
              >
                <Icon name="close" />
              </button>
            </div>
            <div className="field">
              <span className="small muted">Type</span>
              <Select
                label={`Type of ${f.filename}`}
                value={f.upload_as ?? ""}
                options={TYPES}
                placeholder="Choose…"
                disabled={disabled}
                invalid={!f.upload_as}
                onChange={(upload_as) => onChange(f.file_id, { upload_as })}
              />
            </div>
            <label className="field">
              <span className="small muted">Save as</span>
              <span className="path-input">
                <span className="path-prefix" title="The documents folder the graph reads; type the rest of the path">
                  {docsDir}/
                </span>
                <input
                  type="text"
                  aria-label={`Save ${f.filename} as, inside ${docsDir}/`}
                  list={listId}
                  defaultValue={f.dest_path ?? ""}
                  key={f.dest_path ?? ""}
                  disabled={disabled}
                  spellCheck={false}
                  onBlur={(e) => {
                    // a picked folder gets the file's name; else as typed: the server refuses spaces at either end
                    const v = destFromInput(e.target.value, f.filename);
                    if (v.trim() && v !== f.dest_path) onChange(f.file_id, { dest_path: v });
                  }}
                />
              </span>
            </label>
            {current > 1 && (
              <div className="field">
                <span className="small muted">Edited from version</span>
                <Select
                  label={`Version ${f.filename} was edited from`}
                  value={f.base_version ? String(f.base_version) : ""}
                  options={Array.from({ length: current }, (_, i) => current - i).map((v) => ({
                    value: String(v),
                    label: v === current ? `${v} (current)` : String(v),
                  }))}
                  placeholder="Choose…"
                  disabled={disabled}
                  onChange={(v) => onChange(f.file_id, { base_version: Number(v) })}
                />
              </div>
            )}
            {progress[f.file_id] !== undefined && progress[f.file_id] < 1 && (
              <progress value={progress[f.file_id]} max={1} aria-label={`Sending ${f.filename}`} />
            )}
            {matches.map((m) => (
              <p key={m.path} className={`${m.level === "likely" ? "warn" : "muted"} small`}>
                {m.level === "likely" ? "Looks like an update of" : "Maybe an update of"} <code>{m.path}</code> (
                {matchReasons(m)}){" "}
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onChange(f.file_id, { upload_as: "existing_knowledge_update", dest_path: m.path })}
                >
                  Use as update
                </button>
              </p>
            ))}
            {Object.keys(f.sensitive).length > 0 && (
              <Flagged f={f} disabled={disabled} onOverride={(r) => onOverride(f.file_id, r)} />
            )}
            {p && (
              <p className="small muted">
                {p.unchanged
                  ? "Same as the file already there: skipped."
                  : `${p.sections.added.length} sections added, ${p.sections.changed.length} changed, ${p.sections.removed.length} removed, ${p.links_resolved} links found`}
              </p>
            )}
            {mismatch && <p className="warn small">This path looks like a {mismatch}; check the type.</p>}
            {p && !p.in_scope && <p className="warn small">Outside the run’s scope: it will not be in the graph.</p>}
          </div>
        );
      })}
    </div>
  );
}

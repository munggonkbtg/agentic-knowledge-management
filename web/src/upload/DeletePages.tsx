import { useState } from "react";
import { Select } from "../components/Select";
import type { DeleteEntry, DeletePreview, KbDoc } from "../api/uploads";

interface Props {
  deletes: DeleteEntry[];
  previews: DeletePreview[] | null; // after Check
  tree: readonly KbDoc[];
  added: string[]; // destinations of this job's files: a replacement may be one of them
  disabled: boolean;
  onAdd(entry: {
    dest_path: string;
    reason: string;
    replaced_by?: string;
  }): Promise<boolean>; // false: refused
  onRemove(path: string): void;
}

/** Pages this job removes from docs/ (decision 117): a reason is required, a replacement page is optional. */
export function DeletePages({
  deletes,
  previews,
  tree,
  added,
  disabled,
  onAdd,
  onRemove,
}: Props) {
  const [path, setPath] = useState("");
  const [reason, setReason] = useState("");
  const [replacedBy, setReplacedBy] = useState("");
  const taken = new Set(deletes.map((d) => d.dest_path));
  const pages = tree.filter((d) => !taken.has(d.path));
  const targets = [...new Set([...tree.map((d) => d.path), ...added])].filter(
    (p) => p !== path && !taken.has(p),
  );

  return (
    <section className="deletes">
      <h3>Delete a page</h3>
      {deletes.length > 0 && (
        <ul className="plain small">
          {deletes.map((d) => {
            const p = previews?.find((x) => x.dest_path === d.dest_path);
            return (
              <li key={d.dest_path}>
                <strong>{d.dest_path}</strong>: {d.reason}
                {d.replaced_by && <>, replaced by {d.replaced_by}</>}{" "}
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onRemove(d.dest_path)}
                >
                  Keep
                </button>
                {p && (
                  <div className="muted">
                    {p.sections_removed.length} sections removed,{" "}
                    {p.links_broken.length} links from other pages break,{" "}
                    {p.depends_dropped} DEPENDS and {p.related_dropped} RELATED
                    edges dropped
                    {p.links_broken.length > 0 && (
                      <ul className="plain">
                        {p.links_broken.map((l) => (
                          <li key={`${l.doc_id} ${l.href}`} className="warn">
                            {l.doc_id}: {l.href}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <form
        className="delete-form"
        onSubmit={(e) => {
          e.preventDefault();
          void onAdd({
            dest_path: path,
            reason: reason.trim(),
            ...(replacedBy ? { replaced_by: replacedBy } : {}),
          }).then((ok) => {
            if (!ok) return; // refused: keep what was typed
            setPath("");
            setReason("");
            setReplacedBy("");
          });
        }}
      >
        <div className="field">
          <span className="small muted">Page</span>
          <Select
            label="Page to delete"
            value={path}
            options={[
              { value: "", label: "choose…" },
              ...pages.map((d) => ({ value: d.path, label: d.path })),
            ]}
            onChange={setPath}
            disabled={disabled}
          />
        </div>
        <label className="field">
          <span className="small muted">Reason</span>
          <input
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            disabled={disabled}
          />
        </label>
        <div className="field">
          <span className="small muted">Replaced by</span>
          <Select
            label="Replaced by"
            value={replacedBy}
            options={[
              { value: "", label: "none" },
              ...targets.map((p) => ({ value: p, label: p })),
            ]}
            onChange={setReplacedBy}
            disabled={disabled}
          />
        </div>
        <button type="submit" disabled={disabled || !path || !reason.trim()}>
          Delete
        </button>
      </form>
    </section>
  );
}

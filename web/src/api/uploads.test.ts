import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./client";
import {
  blockedKinds,
  defaultDest,
  destFromInput,
  folders,
  matchReasons,
  putFile,
  send,
  stepStates,
  type KbDoc,
} from "./uploads";

const tree: KbDoc[] = [
  { path: "guide/setup.md", doc_id: "guide/setup.md", title: "Setup", sha256: "a", version: 1 },
  { path: "guide/deep/deploy.md", doc_id: "guide/deep/deploy.md", title: "Deploy", sha256: "b", version: 2 },
  { path: "README.md", doc_id: "README.md", title: "Handbook", sha256: "c", version: 1 },
];

describe("stepStates", () => {
  it("marks steps before the current one done and the current one active", () => {
    expect(stepStates({ kind: "upload", status: "running", step: "g1" })).toEqual([
      "done",
      "done",
      "active",
      "pending",
      "pending",
    ]);
  });
  it("shows a failure in a step the stepper does not show", () => {
    expect(stepStates({ kind: "upload", status: "failed", step: "prune" })).toEqual([
      "done",
      "done",
      "done",
      "done",
      "failed",
    ]);
    expect(stepStates({ kind: "upload", status: "failed", step: "finish" })).toEqual([
      "done",
      "done",
      "done",
      "done",
      "failed",
    ]);
    // never started, or a rollback that failed: no step is blamed
    expect(stepStates({ kind: "upload", status: "failed", step: null })).toEqual(Array(5).fill("pending"));
    expect(stepStates({ kind: "upload", status: "failed", step: "rollback" })).toEqual(Array(5).fill("pending"));
  });
  it("folds steps the stepper does not show into their neighbours", () => {
    // prune runs between g2 and g5: g2 is done, g5 not started
    expect(stepStates({ kind: "upload", status: "running", step: "prune" })).toEqual([
      "done",
      "done",
      "done",
      "done",
      "pending",
    ]);
  });
  it("shows a failed step, a waiting decision, and a finished job", () => {
    expect(stepStates({ kind: "upload", status: "failed", step: "g2" })[3]).toBe("failed");
    expect(stepStates({ kind: "depends", status: "needs_decision", step: "g5" })).toEqual(["done", "done", "waiting"]);
    expect(stepStates({ kind: "depends", status: "succeeded", step: null })).toEqual(["done", "done", "done"]);
    expect(stepStates({ kind: "upload", status: "queued", step: null })).toEqual(Array(5).fill("pending"));
  });
});

describe("destinations", () => {
  it("defaults to the one existing document with that name, else the docs root", () => {
    expect(defaultDest("Setup.md", tree)).toBe("guide/setup.md");
    expect(defaultDest("new.md", tree)).toBe("new.md");
  });
  it("says why a document is suggested as the update target", () => {
    const m = { path: "p.md", level: "likely" as const, name_ratio: 0.957 };
    expect(matchReasons({ ...m, reasons: ["similar_name", "same_title", "same_headings"], headings_shared: [5, 6] })).toBe(
      "similar file name 0.957, same title, 5/6 headings",
    );
  });
  it("puts the file's own name into a picked folder", () => {
    expect(destFromInput("guide/", "a.md")).toBe("guide/a.md");
    expect(destFromInput("guide/b.md", "a.md")).toBe("guide/b.md");
    expect(destFromInput("/guide/b.md", "a.md")).toBe("guide/b.md");
    expect(destFromInput("/", "a.md")).toBe("a.md");
  });
  it("lists every folder", () => {
    expect(folders(tree)).toEqual(["guide", "guide/deep"]);
  });
});

describe("requests", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends JSON bodies and turns {detail} into ApiError", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ detail: "job is running" }), { status: 409 }));
    vi.stubGlobal("fetch", fetch);
    await expect(send("PATCH", "/api/uploads/j/files/f1", { upload_as: "new_knowledge" })).rejects.toEqual(
      new ApiError(409, "job is running"),
    );
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/uploads/j/files/f1");
    expect(init.method).toBe("PATCH");
    expect(init.body).toBe('{"upload_as":"new_knowledge"}');
  });

  it("puts a file with XMLHttpRequest and reports progress", async () => {
    const sent: { method?: string; url?: string; body?: unknown } = {};
    class FakeXHR {
      status = 0;
      responseText = "";
      upload: { onprogress?: (e: { lengthComputable: boolean; loaded: number; total: number }) => void } = {};
      onload?: () => void;
      onerror?: () => void;
      open(method: string, url: string) {
        sent.method = method;
        sent.url = url;
      }
      setRequestHeader() {}
      send(body: unknown) {
        sent.body = body;
        this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 });
        this.status = 413;
        this.responseText = JSON.stringify({ detail: "file is larger than 5 MB" });
        this.onload?.();
      }
    }
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    const progress: number[] = [];
    const file = Object.assign(new Blob(["# A\n"]), { name: "a b.md" });
    await expect(putFile("J1", "f001", file, (x) => progress.push(x))).rejects.toEqual(
      new ApiError(413, "file is larger than 5 MB"),
    );
    expect(sent).toEqual({ method: "PUT", url: "/api/uploads/J1/files/f001?filename=a+b.md", body: file });
    expect(progress).toEqual([0.5]);
  });
});

describe("blockedKinds", () => {
  it("lists flagged kinds no person has overridden", () => {
    expect(blockedKinds({ sensitive: { jwt: 1, email_address: 2 } })).toEqual(["email_address", "jwt"]);
    expect(blockedKinds({ sensitive: { jwt: 1 }, override: { kinds: ["jwt"], reason: "sample", at: "t" } })).toEqual([]);
    expect(blockedKinds({ sensitive: {}, override: null })).toEqual([]);
  });
});

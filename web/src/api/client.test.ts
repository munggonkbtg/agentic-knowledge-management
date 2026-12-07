import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, buildUrl } from "./client";

describe("buildUrl", () => {
  it("encodes node ids and repeats array keys", () => {
    const url = buildUrl("/api/neighbours", {
      run_id: "dev-pods-01",
      node_id: "content/en/docs/pods/_index.md#_intro",
      types: ["CONTAINS", "DEPENDS"],
      limit: undefined,
    });
    expect(url).toBe(
      "/api/neighbours?run_id=dev-pods-01&node_id=content%2Fen%2Fdocs%2Fpods%2F_index.md%23_intro&types=CONTAINS&types=DEPENDS",
    );
    expect(buildUrl("/api/runs")).toBe("/api/runs");
  });
});

describe("error handling", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("turns FastAPI error bodies into ApiError messages", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "bad type" }] }), { status: 422 })),
    );
    await expect(api.runs()).rejects.toEqual(new ApiError(422, "bad type"));
  });
});

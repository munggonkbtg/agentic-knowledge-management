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

describe("api.graph", () => {
  afterEach(() => vi.unstubAllGlobals());
  const part = (n: number, truncated: boolean, total: number) => ({ nodes: Array(n).fill({}), edges: [], truncated, edges_truncated: false, total_nodes: total });
  const serve = (max_nodes: number, answer: (u: URL) => unknown) => {
    const asked: URL[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      const u = new URL(url, "http://x");
      if (u.pathname === "/api/capabilities") return new Response(JSON.stringify({ max_nodes }));
      asked.push(u);
      return new Response(JSON.stringify(answer(u)));
    });
    return asked;
  };

  it.each([1000, 5000])("asks once for every label, up to the server's own cap (%i)", async (cap) => {
    const asked = serve(cap, () => part(779, false, 779));
    expect((await api.graph("r")).nodes).toHaveLength(779);
    expect(asked.map((u) => [u.searchParams.getAll("labels").length, u.searchParams.get("limit")])).toEqual([[4, String(cap)]]);
  });

  it("falls back to pages and sections for a larger run, and says that nodes are missing", async () => {
    const asked = serve(2000, (u) => (u.searchParams.has("labels") ? part(15, true, 9000) : part(900, false, 900)));
    expect(await api.graph("r")).toMatchObject({ truncated: true, total_nodes: 9000, nodes: { length: 900 } });
    expect(asked[1].searchParams.get("limit")).toBe("2000");
  });
});

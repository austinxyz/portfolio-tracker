import { describe, it, expect, vi, afterEach } from "vitest";
import { fetchPositions } from "@/lib/api";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("fetchPositions", () => {
  it("times out and throws if the backend hangs", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    await expect(fetchPositions()).rejects.toThrow(/timeout/i);
  });

  it("names the missing env var instead of sending 'Bearer undefined'", async () => {
    vi.stubEnv("SERVICE_TOKEN", "");
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);

    await expect(fetchPositions()).rejects.toThrow(/SERVICE_TOKEN is not set/);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("strips whitespace pasted around the token", async () => {
    vi.stubEnv("SERVICE_TOKEN", "  a-token\n");
    const fetchSpy = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    await fetchPositions();

    // `vi.fn()` with no signature types its calls as `[][]`, so indexing
    // argument 1 is a type error even though it exists at runtime.
    const init = (fetchSpy.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer a-token");
  });

  it("surfaces the backend's error body, not just the status code", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"invalid token"}', { status: 401 })),
    );

    await expect(fetchPositions()).rejects.toThrow(/401 .*invalid token/);
  });
});

describe("fetchPositions can ask for closed lots too", () => {
  it("puts status=all in the request when asked", async () => {
    // Asserted on the URL that goes out, not on the fact that the function
    // was called. The trades page needs a bucket for every ticker in the
    // ledger, and a ticker sold to zero has no active lot — the default
    // request simply cannot see it.
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const fetchSpy = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    await fetchPositions({ status: "all" });

    // Same cast as above: `vi.fn()` with no signature types its calls as
    // `[][]`, so indexing argument 0 is a type error even though it exists.
    const url = new URL((fetchSpy.mock.calls[0] as unknown as [string, RequestInit])[0]);
    expect(url.searchParams.get("status")).toBe("all");
  });

  it("sends no status at all by default", async () => {
    // The other branch. Always sending status=all would quietly change what
    // every other caller sees — the positions page included.
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const fetchSpy = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    await fetchPositions();

    // Same cast as above: `vi.fn()` with no signature types its calls as
    // `[][]`, so indexing argument 0 is a type error even though it exists.
    const url = new URL((fetchSpy.mock.calls[0] as unknown as [string, RequestInit])[0]);
    expect(url.searchParams.has("status")).toBe(false);
  });
});

/**
 * The data layer the two new views need, plus the date validation that
 * keeps a mistyped URL from taking the page down.
 *
 * The validation lives here rather than in the page because it is a pure
 * function and because it is load-bearing: the backend answers 400 for a
 * malformed or inverted range, and in a Server Component a 400 raises,
 * which sends the whole page to error.tsx. The URL is external input — a
 * mistyped date should drop the filter, not the page.
 */

import { describe, it, expect, vi, afterEach } from "vitest";
import {
  fetchAccounts,
  fetchTrades,
  type Account,
} from "@/lib/api";
import { validRange } from "@/app/trades/dates";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function stubOk(body: string) {
  const spy = vi.fn(async () => new Response(body, { status: 200 }));
  vi.stubGlobal("fetch", spy);
  return spy;
}

const callUrl = (spy: ReturnType<typeof vi.fn>) =>
  (spy.mock.calls[0] as unknown as [string, RequestInit])[0];
const callInit = (spy: ReturnType<typeof vi.fn>) =>
  (spy.mock.calls[0] as unknown as [string, RequestInit])[1];

const ACCOUNTS_BODY = JSON.stringify([
  {
    id: "a1",
    name: "Roth IRA",
    tax_type: "tax_free",
    created_at: "2026-01-01T00:00:00",
    position_count: 3,
  },
  {
    id: "a2",
    name: "新开的账户",
    tax_type: "taxable",
    created_at: "2026-08-01T00:00:00",
    position_count: 0,
  },
]);

describe("fetchAccounts", () => {
  it("hits /api/accounts with the bearer token", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk(ACCOUNTS_BODY);

    await fetchAccounts();

    expect(callUrl(spy)).toMatch(/\/api\/accounts$/);
    const headers = callInit(spy).headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer a-token");
  });

  it("returns tax_type and position_count, which positions cannot supply", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    stubOk(ACCOUNTS_BODY);

    const accounts: Account[] = await fetchAccounts();

    expect(accounts).toHaveLength(2);
    expect(accounts[0].tax_type).toBe("tax_free");
    // The account with nothing in it still comes back. list_accounts uses
    // an outer join precisely so a freshly created account does not vanish.
    expect(accounts[1].position_count).toBe(0);
  });

  it("surfaces the backend's error body, not just the status code", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"invalid token"}', { status: 401 })),
    );

    await expect(fetchAccounts()).rejects.toThrow(/401 .*invalid token/);
  });
});

describe("fetchTrades gains three filters", () => {
  it("passes action, from and to through as query params", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk("[]");

    await fetchTrades({ action: "buy", from: "2026-01-01", to: "2026-08-12" });

    const url = new URL(callUrl(spy));
    expect(url.searchParams.get("action")).toBe("buy");
    expect(url.searchParams.get("from")).toBe("2026-01-01");
    expect(url.searchParams.get("to")).toBe("2026-08-12");
  });

  it("omits the ones that were not supplied", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk("[]");

    await fetchTrades({ account: "Chase" });

    const url = new URL(callUrl(spy));
    expect(url.searchParams.get("account")).toBe("Chase");
    expect(url.searchParams.has("action")).toBe(false);
    expect(url.searchParams.has("from")).toBe(false);
    expect(url.searchParams.has("to")).toBe(false);
  });

  it("still supports the two filters it already had", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk("[]");

    await fetchTrades({ ticker: "NVDA", account: "Roth IRA" });

    const url = new URL(callUrl(spy));
    expect(url.searchParams.get("ticker")).toBe("NVDA");
    expect(url.searchParams.get("account")).toBe("Roth IRA");
  });
});

describe("date range validation", () => {
  it("accepts a well-formed range", () => {
    expect(validRange("2026-01-01", "2026-08-12")).toEqual({
      from: "2026-01-01",
      to: "2026-08-12",
      problem: null,
      // Which ends were dropped, so the filter bar can flag the right box
      // rather than reddening both whenever anything is wrong.
      dropped: {},
    });
  });

  it("accepts either end on its own", () => {
    expect(validRange("2026-01-01", undefined).from).toBe("2026-01-01");
    expect(validRange(undefined, "2026-08-12").to).toBe("2026-08-12");
    expect(validRange(undefined, undefined).problem).toBeNull();
  });

  it("drops a month that does not exist", () => {
    const r = validRange("2026-13-99", undefined);
    expect(r.from).toBeUndefined();
    expect(r.problem).toMatch(/从/);
  });

  it("drops a day that does not exist in that month", () => {
    // 2026 is not a leap year. `new Date("2026-02-30")` does not throw --
    // it rolls over to March 2nd -- so a naive Date-parse check would call
    // this valid and quietly shift the filter by two days.
    const r = validRange("2026-02-30", undefined);
    expect(r.from).toBeUndefined();
    expect(r.problem).toMatch(/从/);
  });

  it("drops something that is not a date at all", () => {
    expect(validRange("yesterday", undefined).from).toBeUndefined();
  });

  it("drops both ends when the range is inverted", () => {
    const r = validRange("2026-08-12", "2026-01-01");
    expect(r.from).toBeUndefined();
    expect(r.to).toBeUndefined();
    expect(r.problem).toMatch(/晚于/);
  });

  it("allows a range whose ends are the same day", () => {
    // The backend's range is closed at both ends, so one day is a legal
    // window, not an inverted one.
    const r = validRange("2026-08-12", "2026-08-12");
    expect(r.problem).toBeNull();
    expect(r.from).toBe("2026-08-12");
  });

  it("keeps the good end when only one is malformed", () => {
    const r = validRange("2026-13-99", "2026-08-12");
    expect(r.from).toBeUndefined();
    expect(r.to).toBe("2026-08-12");
  });
});

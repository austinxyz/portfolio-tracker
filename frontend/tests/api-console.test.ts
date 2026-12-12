/**
 * The two fetchers the console needs, plus the shape of `Position`.
 *
 * Both non-2xx cases are here on purpose. `describeFailure` keeps the status
 * code *and* a slice of the body, and that is the only thing in production
 * that distinguishes the backend's three different 401s (no token, bad
 * token, token without a sub claim) from each other. A fetcher that threw
 * `new Error("request failed")` would pass a naive test and leave a real
 * outage undiagnosable.
 */

import { describe, it, expect, vi, afterEach } from "vitest";
import {
  fetchPortfolioSummary,
  fetchTrades,
  type Position,
} from "@/lib/api";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const SUMMARY_BODY = JSON.stringify({
  total_market_value: 132481.6,
  total_cost_basis: 104220,
  total_unrealized_pnl: 28261.6,
  positions_missing_price: 1,
});

function stubOk(body: string) {
  const spy = vi.fn(async () => new Response(body, { status: 200 }));
  vi.stubGlobal("fetch", spy);
  return spy;
}

function callUrl(spy: ReturnType<typeof vi.fn>): string {
  return (spy.mock.calls[0] as unknown as [string, RequestInit])[0];
}

function callInit(spy: ReturnType<typeof vi.fn>): RequestInit {
  return (spy.mock.calls[0] as unknown as [string, RequestInit])[1];
}

describe("fetchPortfolioSummary", () => {
  it("hits /api/portfolio/summary with the bearer token", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk(SUMMARY_BODY);

    await fetchPortfolioSummary();

    expect(callUrl(spy)).toMatch(/\/api\/portfolio\/summary$/);
    const headers = callInit(spy).headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer a-token");
  });

  it("returns the four fields the overview cards are built from", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    stubOk(SUMMARY_BODY);

    const summary = await fetchPortfolioSummary();

    expect(summary.total_market_value).toBe(132481.6);
    expect(summary.total_cost_basis).toBe(104220);
    expect(summary.total_unrealized_pnl).toBe(28261.6);
    expect(summary.positions_missing_price).toBe(1);
  });

  it("surfaces the backend's error body, not just the status code", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"invalid token"}', { status: 401 })),
    );

    await expect(fetchPortfolioSummary()).rejects.toThrow(/401 .*invalid token/);
  });
});

describe("fetchTrades", () => {
  it("passes ticker and account through as query filters", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk("[]");

    await fetchTrades({ ticker: "NVDA", account: "Roth IRA" });

    const url = new URL(callUrl(spy));
    expect(url.pathname).toBe("/api/trades");
    expect(url.searchParams.get("ticker")).toBe("NVDA");
    // Round-tripped through URLSearchParams: the space must survive as a
    // space, not arrive at the backend as a literal "+" or "%20".
    expect(url.searchParams.get("account")).toBe("Roth IRA");
  });

  it("omits filters that were not supplied", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    const spy = stubOk("[]");

    await fetchTrades({ ticker: "NVDA" });

    const url = new URL(callUrl(spy));
    expect(url.searchParams.get("ticker")).toBe("NVDA");
    expect(url.searchParams.has("account")).toBe(false);
  });

  it("returns the rows the detail panel lists", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    stubOk(
      JSON.stringify([
        {
          id: "t1",
          ticker: "NVDA",
          account: "Roth IRA",
          action: "buy",
          shares: 25,
          price: 388,
          fees: 0,
          trade_date: "2024-03-12",
          note: null,
          created_at: "2024-03-12T00:00:00",
          gross_amount: 9700,
          net_amount: 9700,
        },
      ]),
    );

    const trades = await fetchTrades({ ticker: "NVDA", account: "Roth IRA" });

    expect(trades).toHaveLength(1);
    expect(trades[0].action).toBe("buy");
    expect(trades[0].trade_date).toBe("2024-03-12");
    expect(trades[0].net_amount).toBe(9700);
  });

  it("surfaces the backend's error body, not just the status code", async () => {
    vi.stubEnv("SERVICE_TOKEN", "a-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"nope"}', { status: 400 })),
    );

    await expect(fetchTrades({ ticker: "NVDA" })).rejects.toThrow(/400 .*nope/);
  });
});

describe("Position", () => {
  it("declares every field the backend actually returns", () => {
    // A value assignment rather than a type-only check: tsc --noEmit is in
    // test_commands, so a missing field fails the build, and the runtime
    // assertion below keeps this from being silently deleted as dead code.
    const p: Position = {
      ticker: "NVDA",
      account: "Roth IRA",
      current_shares: 40,
      avg_cost: 412.5,
      cost_basis: 16500,
      market_value: 28164,
      unrealized_pnl: 11664,
      unrealized_pnl_pct: 70.7,
      status: "active",
      price: 704.1,
      price_as_of: "2026-08-11",
      price_age_days: 0,
      bucket: null,
      stop: 620,
      target1: 880,
      target2: null,
      opening_date: "2026-01-01",
      prev_price: 702.29,
      prev_price_as_of: "2026-08-10",
      day_change: 72.4,
      day_change_pct: 2.62,
    };

    expect(Object.keys(p)).toHaveLength(21);
  });

  it("allows null for every field the backend can leave empty", () => {
    const p: Position = {
      ticker: "KWEB",
      account: "Chase",
      current_shares: 150,
      avg_cost: null,
      cost_basis: 0,
      market_value: null,
      unrealized_pnl: null,
      unrealized_pnl_pct: null,
      status: "active",
      price: null,
      price_as_of: null,
      price_age_days: null,
      bucket: null,
      stop: null,
      target1: null,
      target2: null,
      opening_date: null,
      prev_price: 702.29,
      prev_price_as_of: "2026-08-13",
      day_change: 72.4,
      day_change_pct: 2.62,
    };

    expect(p.opening_date).toBeNull();
    expect(p.price_age_days).toBeNull();
  });
});

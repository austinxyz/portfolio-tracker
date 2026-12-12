import { describe, expect, it } from "vitest";

import type { Position } from "@/lib/api";
import { applyFilters, closeHref, readQuery, selectHref } from "@/app/positions/query";

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "KWEB",
    account: "Roth A",
    current_shares: 10,
    avg_cost: 30,
    cost_basis: 300,
    market_value: 280,
    unrealized_pnl: -20,
    unrealized_pnl_pct: -6.7,
    status: "active",
    price: 28,
    price_as_of: "2026-08-18",
    price_age_days: 0,
    bucket: "china",
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: null,
    prev_price_as_of: null,
    day_change: null,
    day_change_pct: null,
    ...over,
  } as Position;
}

describe("the bucket filter", () => {
  it("keeps only the named bucket", () => {
    const rows = [
      position({ ticker: "KWEB", bucket: "china" }),
      position({ ticker: "SPY", bucket: "broad" }),
      position({ ticker: "RKLB", bucket: null }),
    ];

    const out = applyFilters(rows, { bucket: "china" });

    expect(out.map((p) => p.ticker)).toEqual(["KWEB"]);
  });

  it("combines with the account filter rather than replacing it", () => {
    const rows = [
      position({ ticker: "KWEB", account: "Roth A", bucket: "china" }),
      position({ ticker: "KWEB", account: "Roth B", bucket: "china" }),
      position({ ticker: "SPY", account: "Roth A", bucket: "broad" }),
    ];

    const out = applyFilters(rows, { bucket: "china", account: "Roth A" });

    expect(out.map((p) => p.account)).toEqual(["Roth A"]);
    expect(out).toHaveLength(1);
  });

  it("reaches the unclassified positions with a dedicated value", () => {
    // `bucket=none` rather than an empty string: an empty query parameter
    // is indistinguishable from an absent one once it round-trips through
    // a URL, and "show me what still needs filing" is the whole reason the
    // unclassified line on /buckets is clickable.
    const rows = [
      position({ ticker: "KWEB", bucket: "china" }),
      position({ ticker: "RKLB", bucket: null }),
    ];

    const out = applyFilters(rows, { bucket: "none" });

    expect(out.map((p) => p.ticker)).toEqual(["RKLB"]);
  });
});

describe("reading the bucket out of the query string", () => {
  it("lands in the filters, not in the selection", () => {
    const { filters, selection } = readQuery({ bucket: "china" });

    expect(filters.bucket).toBe("china");
    expect(selection).toBeNull();
  });

  it("selecting a position does not filter the table", () => {
    // The failure this pins down actually shipped once, with `account`
    // consumed by both the filter bar and the detail panel: clicking a
    // position silently filtered the table to that account, the chip lit
    // up, and the count dropped. Both halves had passing unit tests --
    // only the wiring between them was wrong.
    const rows = [
      position({ ticker: "KWEB", account: "Roth A", bucket: "china" }),
      position({ ticker: "SPY", account: "Roth B", bucket: "broad" }),
    ];

    const { filters, selection } = readQuery({
      ticker: "KWEB",
      account: "Roth A",
    });

    expect(selection).toEqual({ ticker: "KWEB", account: "Roth A" });
    expect(applyFilters(rows, filters)).toHaveLength(rows.length);
  });
});

describe("navigating away from a bucket-filtered table", () => {
  // The half the earlier scenario never covered. "Selecting a position does
  // not filter the table" pins the bucket-unset direction only; with a
  // bucket set, every link on the page dropped it, so arriving from
  // /buckets and clicking anything at all put all 33 rows back.
  it("keeps the bucket when a position is selected", () => {
    const href = selectHref({ bucket: "china" }, "KWEB", "Roth A");
    const url = new URL(href, "http://x");

    expect(url.searchParams.get("bucket")).toBe("china");
    expect(url.searchParams.get("ticker")).toBe("KWEB");
    expect(url.searchParams.get("account")).toBe("Roth A");
  });

  it("keeps the bucket when the detail panel is closed", () => {
    const url = new URL(closeHref({ bucket: "china", q: "kw" }), "http://x");

    expect(url.searchParams.get("bucket")).toBe("china");
    expect(url.searchParams.get("q")).toBe("kw");
  });
});

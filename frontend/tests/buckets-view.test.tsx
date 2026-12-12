import { describe, expect, it } from "vitest";

import type { Position } from "@/lib/api";
import { summariseBuckets, BUCKET_LABELS } from "@/app/buckets/summary";

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "KWEB",
    account: "Roth A",
    current_shares: 10,
    avg_cost: 30,
    cost_basis: 300,
    market_value: 100,
    unrealized_pnl: -20,
    unrealized_pnl_pct: -6.7,
    status: "active",
    price: 10,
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

describe("summarising positions into buckets", () => {
  it("orders by market value, largest first", () => {
    const summary = summariseBuckets([
      position({ ticker: "KWEB", bucket: "china", market_value: 100 }),
      position({ ticker: "SPY", bucket: "broad", market_value: 300 }),
      position({ ticker: "TQQQ", bucket: "leveraged", market_value: 200 }),
    ]);

    expect(summary.buckets.map((b) => b.bucket)).toEqual([
      "broad", "leveraged", "china",
    ]);
  });

  it("gives the seven a share of one hundred percent between them", () => {
    const summary = summariseBuckets([
      position({ ticker: "SPY", bucket: "broad", market_value: 750 }),
      position({ ticker: "KWEB", bucket: "china", market_value: 250 }),
    ]);

    expect(summary.buckets.map((b) => b.share)).toEqual([75, 25]);
  });

  it("leaves the unclassified out of the buckets and out of the percentages", () => {
    // The failure this prevents: an unclassified position quietly joining
    // a bucket called 其他, which then reads as an ordinary bucket and so
    // never gets looked at again.
    const summary = summariseBuckets([
      position({ ticker: "SPY", bucket: "broad", market_value: 750 }),
      position({ ticker: "KWEB", bucket: "china", market_value: 250 }),
      position({ ticker: "RKLB", bucket: null, market_value: 1000 }),
    ]);

    expect(summary.buckets.map((b) => b.bucket)).toEqual(["broad", "china"]);
    expect(summary.buckets.map((b) => b.share)).toEqual([75, 25]);
    expect(summary.classifiedValue).toBe(1000);
    expect(summary.unclassified.count).toBe(1);
    expect(summary.unclassified.value).toBe(1000);
  });

  it("reports no unclassified when every position is filed", () => {
    // Asserting only that the line appears when there IS something would
    // pass an implementation that always shows it -- reading "0 个未分类"
    // as a standing instruction to go and do something.
    const summary = summariseBuckets([
      position({ ticker: "SPY", bucket: "broad", market_value: 750 }),
    ]);

    expect(summary.unclassified.count).toBe(0);
  });

  it("counts positions, not tickers", () => {
    // KWEB in two accounts is two positions in one bucket. Counting
    // distinct tickers would understate every bucket the owner holds
    // across accounts -- which is the case buckets exist to reveal.
    const summary = summariseBuckets([
      position({ ticker: "KWEB", account: "Roth A", bucket: "china" }),
      position({ ticker: "KWEB", account: "Roth B", bucket: "china" }),
    ]);

    expect(summary.buckets[0].count).toBe(2);
  });

  it("labels every bucket in Chinese", () => {
    // The slug is what travels in the URL and the database; the label is
    // what the owner reads. A missing entry would render the slug, which
    // looks like a bug rather than like a bucket.
    expect(Object.keys(BUCKET_LABELS).sort()).toEqual([
      "blue_chip", "broad", "china", "leveraged", "locked",
      "speculative", "thematic",
    ]);
    expect(BUCKET_LABELS.china).toBe("中国");
    expect(BUCKET_LABELS.speculative).toBe("小盘/投机");
  });
});

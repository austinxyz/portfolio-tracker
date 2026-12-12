import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";

import { BucketsTable } from "../app/buckets/BucketsTable";
import { summariseBuckets } from "../app/buckets/summary";
import type { AnnualGroup, Position } from "../lib/api";

afterEach(cleanup);

/**
 * This year, per bucket -- and the two rows that vanish without it.
 *
 * TWO PLACES DECIDE WHICH ROWS EXIST, and both are built from POSITIONS:
 * `summariseBuckets` groups held positions into buckets, and the
 * unclassified line renders on `unclassified.count > 0`. Annual P&L
 * includes lots emptied during the year, which are in no holdings table at
 * all, so either place left alone silently drops money.
 *
 * THE UNCLASSIFIED ONE IS NOT AN EDGE CASE -- IT IS TODAY. Production has
 * nine unbucketed lots and ALL NINE are already closed, so the count is 0
 * and that row does not render at all. Adding the column without changing
 * this would drop nine lots' worth of annual P&L on day one, and the only
 * thing that would notice is the column failing to add back to the total.
 *
 * Changing only one of the two is the failure `overview-two-column` was
 * BLOCKed for: the accounts side learned "keep a row even when everything
 * is unpriced" and the buckets side did not.
 */

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAA",
    account: "Chase",
    current_shares: 100,
    avg_cost: 10,
    price: 12,
    price_as_of: "2026-08-26",
    prev_price: 11.9,
    prev_price_as_of: "2026-08-25",
    market_value: 1200,
    cost_basis: 1000,
    unrealized_pnl: 200,
    unrealized_pct: 20,
    day_change: 10,
    bucket: "broad",
    ...over,
  } as Position;
}

/** Every position on this page is bucketed -- which is production's state. */
const HELD: Position[] = [position(), position({ ticker: "BBB", bucket: "china", market_value: 500 })];

function view(held: Position[], byBucket: AnnualGroup[] | null) {
  return render(
    <BucketsTable summary={summariseBuckets(held, byBucket)} positions={held} />,
  );
}

function rowLabels(container: HTMLElement) {
  return [...container.querySelectorAll("tbody tr")].map((tr) =>
    (tr.textContent ?? "").slice(0, 40),
  );
}

describe("the unclassified row", () => {
  it("appears when nothing unbucketed is held but something unbucketed earned", () => {
    // Production, exactly: nine unbucketed lots, every one of them closed.
    const { container } = view(HELD, [
      { name: "broad", total: 200, taxable_realized: 0 },
      { name: "china", total: 100, taxable_realized: 0 },
      { name: "unclassified", total: 340, taxable_realized: 0 },
    ]);

    const row = container.querySelector("[data-unclassified]");
    expect(row).not.toBeNull();
    expect(row!.textContent).toContain("340");
  });

  it("stays away when nothing unbucketed is held AND nothing unbucketed earned", () => {
    // The other half. Without it, a row rendered unconditionally passes the
    // test above -- and "0 个未分类" reads as an instruction to go and file
    // something, which is the reason the row was conditional to begin with.
    const { container } = view(HELD, [
      { name: "broad", total: 200, taxable_realized: 0 },
      { name: "china", total: 100, taxable_realized: 0 },
    ]);

    expect(container.querySelector("[data-unclassified]")).toBeNull();
  });
});

describe("a bucket emptied during the year", () => {
  it("keeps its row, with no market value and no share", () => {
    // Nothing in HELD is speculative, so this bucket exists only in the
    // annual cut. Its row has to be there or its P&L has nowhere to go.
    //
    // NOT VISIBLE IN PRODUCTION: all seven buckets still hold an active
    // lot, so no bucket row disappears there today. Unit-tested only, and
    // the VISUAL DIFF cannot reach it.
    const { container } = view(HELD, [
      { name: "broad", total: 200, taxable_realized: 0 },
      { name: "china", total: 100, taxable_realized: 0 },
      { name: "speculative", total: 55, taxable_realized: 0 },
    ]);

    const row = [...container.querySelectorAll("tbody tr")].find((tr) =>
      (tr.textContent ?? "").includes("投机"),
    );
    expect(row).toBeDefined();
    expect(row!.textContent).toContain("55");
    // PER CELL, not "an em dash appears somewhere in the row". The looser
    // form was satisfied by the market-value cell alone and let the share
    // cell render 0.0% -- a claim that this bucket is 0% of the portfolio,
    // where the truth is that it has no share to state.
    const cell = (col: string) =>
      row!.querySelector(`[data-col='${col}']`)?.textContent ?? "";
    expect(cell("value")).toContain("—");
    expect(cell("share")).toContain("—");
    expect(cell("basis")).toContain("—");
  });
});

describe("the bucket column adds back to the total", () => {
  it("totals the same figure the annual endpoint reports", () => {
    const { container } = view(HELD, [
      { name: "broad", total: 200, taxable_realized: 0 },
      { name: "china", total: 100, taxable_realized: 0 },
      { name: "unclassified", total: 340, taxable_realized: 0 },
      { name: "speculative", total: 55, taxable_realized: 0 },
    ]);

    const total = container.querySelector("[data-col='year-total']");
    expect(total).not.toBeNull();
    // 200 + 100 + 340 + 55. The two rows that would otherwise vanish are
    // 395 of it -- more than half.
    expect(total!.textContent).toContain("695");
  });

  it("shows every row the total is made of, so the column visibly adds up", () => {
    // The totals cell reads the endpoint and is deliberately INDEPENDENT of
    // which rows rendered -- which means dropping a row leaves the total
    // unchanged and nothing on screen disagrees. Both half-fix probes
    // (bucket rows only, unclassified only) were caught by their own tests
    // and NOT by the totals assertion above; this is the one that closes
    // that gap.
    const { container } = view(HELD, [
      { name: "broad", total: 200, taxable_realized: 0 },
      { name: "china", total: 100, taxable_realized: 0 },
      { name: "unclassified", total: 340, taxable_realized: 0 },
      { name: "speculative", total: 55, taxable_realized: 0 },
    ]);

    const money = (t: string | null) =>
      t && /[\d,]+\.\d\d/.test(t)
        ? Number(t.replace(/[^\d.-]/g, "").replace(/^-/, "-"))
        : 0;
    const rows = [...container.querySelectorAll("tbody tr")]
      .filter((tr) => !(tr.textContent ?? "").includes("合计"))
      .map((tr) => money(tr.querySelector("[data-col='year']")?.textContent ?? null));

    expect(rows.reduce((a, b) => a + b, 0)).toBeCloseTo(695, 2);
  });
});

describe("when the response predates the bucket cut", () => {
  it("leaves the column unavailable rather than rendering NaN", () => {
    const { container } = view(HELD, null);

    expect(container.textContent).not.toContain("NaN");
    expect(rowLabels(container).length).toBeGreaterThan(0);
  });
});

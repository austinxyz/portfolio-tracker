/**
 * The positions page against the design: two dates in the subtitle, the
 * prior close under the current price, and a bucket column.
 *
 * All three read data the API already returns -- `prev_price`,
 * `prev_price_as_of` and `bucket` are on PositionOut. Nothing here needs
 * the backend to change.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { PositionsTable } from "@/app/positions/PositionsTable";
import { positionsSubtitle } from "@/app/positions/subtitle";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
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
    bucket: "blue_chip",
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 704.98,
    prev_price_as_of: "2026-08-10",
    day_change: -35.2,
    day_change_pct: -0.1,
    ...over,
  } as Position;
}

const noDay = (over: Partial<Position> = {}) =>
  position({ prev_price: null, prev_price_as_of: null, day_change: null, ...over });

describe("the subtitle", () => {
  it("names the day the prices come from and the day they are compared to", () => {
    // The sidebar's quote stamp names the first day only. Which day the
    // day-change is measured against is not derivable from it.
    expect(positionsSubtitle([position()])).toContain("2026-08-11");
    expect(positionsSubtitle([position()])).toContain("2026-08-10");
  });

  it("says there is no comparable day rather than inventing one", () => {
    const text = positionsSubtitle([noDay()]);

    expect(text).toContain("无可比");
    expect(text).not.toContain("2026-08-10");
  });
});

describe("the current price cell", () => {
  it("carries the prior close underneath", () => {
    render(<PositionsTable positions={[position()]} />);

    const cell = document.querySelector("[data-col='price']")!;
    expect(cell.textContent).toContain("704.10");
    expect(cell.textContent).toContain("704.98");
  });

  it("drops that line entirely when there is no comparable day", () => {
    // Not a dash and not a zero: no comparable day and a prior close of
    // zero are different claims, and only asserting the happy case passes
    // for an implementation that always renders the line.
    render(<PositionsTable positions={[noDay()]} />);

    const cell = document.querySelector("[data-col='price']")!;
    expect(cell.textContent).not.toContain("昨收");
  });
});

describe("the bucket column", () => {
  it("shows the bucket's Chinese label", () => {
    render(<PositionsTable positions={[position()]} />);

    expect(document.querySelector("[data-col='bucket']")!.textContent).toContain("蓝筹");
  });

  it("shows a placeholder for an unfiled ticker", () => {
    render(<PositionsTable positions={[position({ bucket: null })]} />);

    const cell = document.querySelector("[data-col='bucket']")!;
    expect(cell.textContent).not.toContain("蓝筹");
    expect(cell.textContent!.trim()).not.toBe("");
  });

  it("is dropped from the narrow table, like 成本价 and 现价", () => {
    // The narrow table's bargain is "fewer columns", not "a different set
    // of questions" -- so this goes out with the other per-share figures.
    render(<PositionsTable positions={[position()]} narrow />);

    expect(document.querySelector("[data-col='bucket']")).toBeNull();
    expect(screen.queryByText("桶")).toBeNull();
  });
});

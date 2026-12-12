/**
 * The line above the cards: which two trading days were compared, and which
 * holding moved most.
 *
 * Both halves are derived from the positions the page already has --
 * `price_as_of` / `prev_price_as_of` are the same fields the grouped view
 * stamps its header with. A second call to /api/portfolio/summary would put
 * a second source of truth behind one sentence.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { TopLine } from "@/app/overview/TopLine";

// globals is false in vitest.config, so the automatic cleanup never
// registers and the previous case's DOM is still mounted for the next query.
afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "KWEB",
    account: "Chase",
    current_shares: 100,
    avg_cost: 30,
    cost_basis: 3000,
    market_value: 3200,
    unrealized_pnl: 200,
    unrealized_pnl_pct: 6.7,
    status: "open",
    price: 32,
    price_as_of: "2026-08-11",
    price_age_days: 0,
    bucket: null,
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 33.77,
    prev_price_as_of: "2026-08-10",
    day_change: -177,
    day_change_pct: -5.2,
    ...over,
  };
}

describe("the top line, normal state", () => {
  it("names both compared days and the biggest mover", () => {
    render(
      <TopLine
        positions={[
          position(),
          position({ ticker: "EBAY", day_change: 12.5, day_change_pct: 0.4 }),
        ]}
      />,
    );

    const line = screen.getByTestId("topline");
    expect(line).toHaveTextContent("2026-08-11");
    expect(line).toHaveTextContent("08-10");
    expect(line).toHaveTextContent("KWEB");
    expect(line).toHaveTextContent("−$177.00");
  });
});

describe("biggest is by absolute value, not by direction", () => {
  it("reports the +300 when the other holding is only −200", () => {
    // The only case that separates three implementations that agree
    // everywhere else: "most fallen", "smallest", and "largest by absolute
    // value". A fixture where the fall is also the biggest absolute move
    // cannot tell them apart.
    render(
      <TopLine
        positions={[
          position({ ticker: "NVDA", day_change: 300, day_change_pct: 1.2 }),
          position({ ticker: "KWEB", day_change: -200, day_change_pct: -0.9 }),
        ]}
      />,
    );

    const line = screen.getByTestId("topline");
    expect(line).toHaveTextContent("NVDA");
    expect(line).toHaveTextContent("+$300.00");
    expect(line).not.toHaveTextContent("KWEB");
  });
});

describe("a holding with no comparable day is not in the running", () => {
  it("skips it even when every comparable holding was flat", () => {
    // The fixture has to be one where the null-day holding WOULD win: with
    // the guard removed, Math.abs(null) is 0, so it only takes the crown
    // when every real comparison came out at 0 -- a flat day, which is an
    // ordinary thing for a day to be. A fixture with any nonzero mover
    // passes with or without the guard and constrains nothing.
    //
    // It also carries the NEWEST quote date, so an implementation that
    // stamps the line from the newest quote rather than from the winner
    // names a day it never compared against anything.
    render(
      <TopLine
        positions={[
          position({
            ticker: "ZZZZ",
            price_as_of: "2026-08-12",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
          position({ ticker: "EBAY", day_change: 0, day_change_pct: 0 }),
        ]}
      />,
    );

    const line = screen.getByTestId("topline");
    expect(line).not.toHaveTextContent("ZZZZ");
    expect(line).not.toHaveTextContent("2026-08-12");
    expect(line).not.toHaveTextContent("NaN");
    expect(line).toHaveTextContent("EBAY");
    expect(line).toHaveTextContent("2026-08-11");
  });
});

describe("not one comparable day in the whole table", () => {
  it("says so, and names no date and no mover", () => {
    // What a brand-new deployment looks like: one day of prices and nothing
    // to measure it against. Printing a date here would make "there was
    // nothing to compare" look like "we compared and nothing moved", and
    // printing $0.00 would make it look like a flat day.
    render(
      <TopLine
        positions={[
          position({
            ticker: "KWEB",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
          position({
            ticker: "EBAY",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
        ]}
      />,
    );

    const line = screen.getByTestId("topline");
    expect(line).toHaveTextContent("无可比交易日");
    // Asserted on the absence of the DATA, not just the presence of the
    // sentence: a line that explains itself and then prints a date anyway
    // satisfies the sentence assertion alone.
    expect(line.textContent).not.toMatch(/\d{4}-\d{2}-\d{2}/);
    expect(line.textContent).not.toMatch(/\d{2}-\d{2}/);
    expect(line).not.toHaveTextContent("KWEB");
    expect(line).not.toHaveTextContent("EBAY");
    expect(line).not.toHaveTextContent("$");
    expect(line).not.toHaveTextContent("最大变动");
  });
});

describe("the overview page actually renders it, above the cards", () => {
  it("mounts TopLine before SummaryCards, from the positions it already has", async () => {
    // The wiring, not the component. Both halves of this round have been
    // unit-tested green while the page mounted neither -- and "above the
    // cards" is a spec requirement, not a preference. Asserted on the
    // source because the page is an async server component.
    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const src = readFileSync(path.join(process.cwd(), "app/page.tsx"), "utf-8");

    expect(src).toContain("<TopLine positions={positions} />");
    expect(src.indexOf("<TopLine")).toBeLessThan(src.indexOf("<SummaryCards"));
    // Derived from the positions already fetched -- a second call for the
    // same sentence would be a second source of truth for it.
    expect(src).not.toMatch(/fetchPortfolioSummary\(\)[\s\S]*fetchPortfolioSummary\(\)/);
  });
});

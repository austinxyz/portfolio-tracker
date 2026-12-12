/**
 * Year chips and the ticker search box.
 *
 * The year is NOT a new URL key. It writes the date range that already
 * exists, and its selected state is read back off that range. Two keys for
 * one condition would force an answer to "what does year=2025 with
 * from=2026-03-01 mean", and every answer is wrong at some entry point.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Trade } from "@/lib/api";
import { readFileSync } from "node:fs";
import path from "node:path";
import { TradeFilters } from "@/app/trades/TradeFilters";
import type { TradeQuery } from "@/app/trades/query";
import { ledgerYears, yearOf, yearRange } from "@/app/trades/years";

afterEach(cleanup);

function trade(date: string): Trade {
  return {
    id: date, ticker: "AAPL", account: "Chase", action: "buy", shares: 1,
    price: 1, fees: 0, trade_date: date, note: null,
    created_at: `${date}T00:00:00Z`, gross_amount: 1, net_amount: 1,
    cost_basis_per_share: null, realized_pnl: null,
  } as Trade;
}

describe("a year is a date range", () => {
  it("writes both ends of it", () => {
    expect(yearRange(2025)).toEqual({ from: "2025-01-01", to: "2025-12-31" });
  });
});

describe("reading the year back off the range", () => {
  it("recognises a range that is exactly one year", () => {
    expect(yearOf({ from: "2025-01-01", to: "2025-12-31" })).toBe(2025);
  });

  it("recognises nothing in a hand-typed range that spans two", () => {
    // The negative branch. Without it, an implementation that just reads
    // the year off `from` passes the case above and highlights 2025 for a
    // range that is mostly 2026.
    expect(yearOf({ from: "2025-06-01", to: "2026-03-01" })).toBeNull();
  });

  it("recognises nothing when only one end is set", () => {
    expect(yearOf({ from: "2025-01-01" })).toBeNull();
    expect(yearOf({})).toBeNull();
  });
});

describe("which years to offer", () => {
  it("takes them from the ledger, newest first", () => {
    const years = ledgerYears([trade("2024-03-02"), trade("2026-01-09"), trade("2024-11-30")]);

    expect(years).toEqual([2026, 2024]);
  });

  it("offers nothing for an empty ledger", () => {
    // Not "the current year": a chip that returns nothing is a control that
    // teaches the reader to distrust the bar.
    expect(ledgerYears([])).toEqual([]);
  });
});

describe("the year chips on the bar", () => {
  const bar = (query: Partial<TradeQuery> = {}) =>
    render(
      <TradeFilters
        query={{ page: 1, per: 50, ...query }}
        accounts={[]}
        accountCounts={{}}
        shown={0}
        problem={null}
        years={[2026, 2025, 2024]}
      />,
    );

  it("links each year to the range it means, and never to a year key", () => {
    bar();

    const chip = screen.getByTestId("year-chip-2025");
    expect(chip).toHaveAttribute("href", "/trades?from=2025-01-01&to=2025-12-31");
    expect(chip.getAttribute("href")).not.toContain("year=");
  });

  it("marks the year the current range denotes", () => {
    bar({ from: "2025-01-01", to: "2025-12-31" });

    expect(screen.getByTestId("year-chip-2025")).toHaveAttribute("aria-current", "page");
  });

  it("marks nothing for a range that is not a year", () => {
    bar({ from: "2025-06-01", to: "2026-03-01" });

    expect(screen.queryAllByTestId(/^year-chip-\d/).filter((c) => c.getAttribute("aria-current")))
      .toHaveLength(0);
    // 全部 is not selected either — a range IS set, just not a year's.
    expect(screen.getByTestId("year-chip-all")).not.toHaveAttribute("aria-current");
  });
});

describe("the ticker search box", () => {
  it("is a GET form, not a client component", () => {
    const src = readFileSync(
      path.join(process.cwd(), "app/trades/TradeFilters.tsx"),
      "utf-8",
    );

    expect(src).toContain('name="ticker"');
    expect(src).not.toContain("useState");
  });

  it("carries the other conditions through, from one shared place", () => {
    // Every form on this bar carries the same set, built once. Three exits
    // were enumerated by hand last round and there turned out to be three;
    // the fourth is this box, and duplicating the list again is how the
    // next one gets missed.
    const src = readFileSync(
      path.join(process.cwd(), "app/trades/TradeFilters.tsx"),
      "utf-8",
    );

    expect(src.match(/<CarriedFields/g)?.length).toBeGreaterThanOrEqual(2);
    expect(src).toMatch(/function CarriedFields/);
  });
});

describe("the page hands the bar the years it found", () => {
  it("derives them from the ledger, not from a constant", () => {
    const src = readFileSync(path.join(process.cwd(), "app/trades/page.tsx"), "utf-8");

    expect(src).toContain("ledgerYears(");
    expect(src).toMatch(/years=\{/);
  });
});

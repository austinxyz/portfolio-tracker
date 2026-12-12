/**
 * The account whose positions are all unpriced.
 *
 * Two existing behaviours collide here. `AccountBars` kept such an account
 * and sorted it last, with a comment saying it is not zero. The ring
 * excluded it entirely, because the denominator is priced value and an arc
 * of zero would claim the account is empty. Merging the two forced a choice.
 *
 * The choice: the row stays (dropping it makes a real account vanish from
 * the page), it gets no dot (there is no arc for a dot to point at), and its
 * share is a dash rather than 0% — zero is a number someone could act on,
 * and "nobody has priced this" is not.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { NO_VALUE } from "@/app/format";
import { Distribution } from "@/app/overview/Distribution";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAPL", account: "Chase", current_shares: 10, avg_cost: 100,
    cost_basis: 1000, market_value: 1200, unrealized_pnl: 200,
    unrealized_pnl_pct: 20, status: "active", price: 120,
    price_as_of: "2026-08-11", price_age_days: 0, bucket: "blue_chip",
    stop: null, target1: null, target2: null, opening_date: null,
    prev_price: 119, prev_price_as_of: "2026-08-10", day_change: 10,
    day_change_pct: 0.8, ...over,
  };
}

const UNPRICED = position({
  account: "E*TRADE",
  ticker: "NOQUOTE",
  price: null,
  price_as_of: null,
  price_age_days: null,
  market_value: null,
  unrealized_pnl: null,
  unrealized_pnl_pct: null,
});

const MIXED = [
  position({ account: "Chase", market_value: 6000, cost_basis: 5000, unrealized_pnl: 1000 }),
  position({ account: "Roth IRA", market_value: 4000, cost_basis: 3000, unrealized_pnl: 1000 }),
  UNPRICED,
];

describe("an account nobody could price", () => {
  it("keeps its row, with a dash for the share and no dot", () => {
    // Three assertions together on purpose. Dropping any one of them lets a
    // different wrong implementation through: without the first the row can
    // vanish, without the second it can read 0.0%, without the third it can
    // claim a slice of a ring it is not on.
    const { container } = render(<Distribution positions={MIXED} mode="account" />);

    const row = screen.getByTestId("row-E*TRADE");
    expect(row).toBeInTheDocument();

    const share = row.querySelector("[data-share]")!;
    expect(share).toHaveTextContent(NO_VALUE);
    expect(share.textContent).not.toContain("0.0%");

    expect(row.querySelector("[data-dot]")).toBeNull();
    expect(container.querySelector("[data-slice='E*TRADE']")).toBeNull();
  });

  it("shows a dash for its money too, not $0.00", () => {
    render(<Distribution positions={MIXED} mode="account" />);

    const row = screen.getByTestId("row-E*TRADE");
    expect(row).toHaveTextContent(NO_VALUE);
    expect(row.textContent).not.toContain("$0.00");
  });

  it("sorts last, after every account that has a value", () => {
    const { container } = render(<Distribution positions={MIXED} mode="account" />);

    const rows = [...container.querySelectorAll("[data-testid^='row-']")].map((r) =>
      r.getAttribute("data-testid"),
    );

    expect(rows[rows.length - 1]).toBe("row-E*TRADE");
  });

  it("still counts its positions", () => {
    // The one number that IS known about it.
    render(<Distribution positions={MIXED} mode="account" />);

    expect(screen.getByTestId("row-E*TRADE")).toHaveTextContent("1 个持仓");
  });
});

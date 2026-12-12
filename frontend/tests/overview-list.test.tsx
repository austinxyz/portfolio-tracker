/**
 * The ring's legend and the per-account bars, merged into one list.
 *
 * The design source lists the same accounts twice inside one card — once as
 * a compact legend, once as bars — which is four accounts becoming eight
 * rows here and six becoming twelve on the real data. They answer the same
 * question about the same money, so they are one list.
 *
 * The trap this file mostly exists for: `Slice.pct` means SHARE OF THE RING
 * while `AccountMoney.pct` means UNREALISED PERCENTAGE. Two types, the same
 * field name, opposite meanings — and the merged row shows both numbers
 * side by side. Every fixture here gives them different values, because a
 * fixture where they match cannot tell a swap from correct code.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { readFileSync } from "node:fs";
import path from "node:path";

import type { Position } from "@/lib/api";
import { Distribution } from "@/app/overview/Distribution";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAPL",
    account: "Chase 个人",
    current_shares: 10,
    avg_cost: 100,
    cost_basis: 1000,
    market_value: 1200,
    unrealized_pnl: 200,
    unrealized_pnl_pct: 20,
    status: "active",
    price: 120,
    price_as_of: "2026-08-11",
    price_age_days: 0,
    bucket: "blue_chip",
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 119,
    prev_price_as_of: "2026-08-10",
    day_change: 10,
    day_change_pct: 0.8,
    ...over,
  };
}

/** Four accounts whose SHARE and UNREALISED PERCENTAGE are different numbers.
 *
 * Roth IRA is the load-bearing one: 31.2% of the portfolio, up 56.8% on its
 * own cost. A fixture where those coincide proves nothing about which field
 * the row is reading. */
const FOUR = [
  // DELIBERATELY NOT in value order. Written descending, the input order and
  // the sorted order coincide and the ordering case cannot fail -- a probe
  // that removed the sort left the whole suite green until this was fixed.
  position({ account: "E*TRADE", market_value: 19791, cost_basis: 18000, unrealized_pnl: 1791 }),
  position({ account: "Roth IRA", market_value: 40286.75, cost_basis: 25692, unrealized_pnl: 14594.75 }),
  position({ account: "Chase 个人", market_value: 47876.8, cost_basis: 43171, unrealized_pnl: 4705.8 }),
  position({ account: "Fidelity 401k", market_value: 40851, cost_basis: 35460, unrealized_pnl: 5391 }),
];

describe("one list, not two", () => {
  it("names each account exactly once", () => {
    // Counted by name rather than by row: a row count is also satisfied by
    // an implementation that lists everything twice and renders half.
    const { container } = render(<Distribution positions={FOUR} mode="account" />);
    const text = container.textContent ?? "";

    for (const name of ["Chase 个人", "Fidelity 401k", "Roth IRA", "E*TRADE"]) {
      expect(text.split(name).length - 1, `${name} appears once`).toBe(1);
    }
  });

  it("is the only account list the overview renders", () => {
    // The duplication lives at the page level, where the legend and the bars
    // were two separate components. Nothing inside Distribution can see that.
    const src = readFileSync(path.join(process.cwd(), "app/page.tsx"), "utf-8");

    expect(src).not.toContain("<AccountBars");
  });
});

describe("a row carries both percentages, and they are different numbers", () => {
  it("shows the share and the unrealised percentage side by side", () => {
    render(<Distribution positions={FOUR} mode="account" />);

    const row = screen.getByTestId("row-Roth IRA");

    // Share of the portfolio: 40,286.75 / 148,805.55.
    expect(row.querySelector("[data-share]")).toHaveTextContent("27.1%");
    // Unrealised against its own cost: 14,594.75 / 25,692.
    expect(row.querySelector("[data-gain]")).toHaveTextContent("+56.8%");
  });

  it("carries the money, the count and a bar", () => {
    render(<Distribution positions={FOUR} mode="account" />);

    const row = screen.getByTestId("row-Roth IRA");

    expect(row).toHaveTextContent("$40,286.75");
    expect(row).toHaveTextContent("1 个持仓");
    expect(row.querySelector("[data-bar]")).toBeTruthy();
  });

  it("gives the row a dot in the same colour as its arc", () => {
    const { container } = render(<Distribution positions={FOUR} mode="account" />);

    const dot = screen.getByTestId("row-Roth IRA").querySelector("[data-dot]") as HTMLElement;
    const arc = container.querySelector("[data-slice='Roth IRA']") as SVGElement;

    // Normalised: an inline style comes back as rgb(), the SVG attribute
    // stays as authored. Comparing the raw strings compares notations.
    const toRgb = (v: string) => {
      const m = /^#([0-9a-f]{6})$/i.exec(v.trim());
      if (!m) return v.trim();
      const n = parseInt(m[1], 16);
      return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
    };

    expect(toRgb(dot.style.background)).toBe(toRgb(arc.getAttribute("stroke")!));
  });
});

describe("the list is ordered the way the ring is", () => {
  it("runs from largest priced value down", () => {
    const { container } = render(<Distribution positions={FOUR} mode="account" />);

    const rows = [...container.querySelectorAll("[data-testid^='row-']")].map((r) =>
      r.getAttribute("data-testid"),
    );

    expect(rows).toEqual([
      "row-Chase 个人",
      "row-Fidelity 401k",
      "row-Roth IRA",
      "row-E*TRADE",
    ]);
  });
});

/**
 * The bucket tab's list, and the denominator it divides by.
 *
 * `BucketRow.share` on the buckets page divides by the SEVEN buckets. The
 * ring here divides by every account. Reuse the first inside this card and
 * the same bucket carries two different percentages, one directly above the
 * other, each correct about its own question.
 *
 * Every fixture below therefore contains something UNFILED — that is the
 * only thing that makes the two denominators differ. With everything filed
 * they are the same number and none of this could fail.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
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

/** 6,000 filed + 4,000 unfiled.
 *
 * Against every account the filed bucket is 60%. Against the seven buckets
 * alone it would be 100% — which is exactly the wrong number to print under
 * a ring that says 60%. */
const WITH_UNFILED = [
  position({ ticker: "MSFT", bucket: "blue_chip", market_value: 6000, cost_basis: 5000, unrealized_pnl: 1000 }),
  position({ ticker: "ARKG", bucket: null, market_value: 4000, cost_basis: 5000, unrealized_pnl: -1000 }),
];

describe("the bucket list divides by the ring's denominator", () => {
  it("says the same percentage as the arc directly above it", () => {
    // Read from BOTH places in one case. Asserting each separately is how
    // they drift apart while each stays internally consistent.
    const { container } = render(<Distribution positions={WITH_UNFILED} mode="bucket" />);

    const arc = container.querySelector("[data-slice='blue_chip']")!;
    const fromArc = Number(arc.getAttribute("stroke-dasharray")!.split(" ")[0]);
    const fromRow = parseFloat(
      screen.getByTestId("row-blue_chip").querySelector("[data-share]")!.textContent!,
    );

    expect(fromRow).toBeCloseTo(fromArc, 1);
    // And it is the all-accounts number, not the seven-buckets one.
    expect(fromRow).toBeCloseTo(60, 1);
    expect(fromRow).not.toBeCloseTo(100, 1);
  });

  it("gives a bucket row the same seven parts an account row has", () => {
    render(<Distribution positions={WITH_UNFILED} mode="bucket" />);

    const row = screen.getByTestId("row-blue_chip");
    expect(row).toHaveTextContent("蓝筹");
    expect(row).toHaveTextContent("$6,000.00");
    expect(row.querySelector("[data-share]")).toBeTruthy();
    expect(row.querySelector("[data-gain]")).toHaveTextContent("+20.0%");
    expect(row.querySelector("[data-bar]")).toBeTruthy();
    expect(row.querySelector("[data-dot]")).toBeTruthy();
    expect(row).toHaveTextContent("1 个持仓");
  });
});

describe("unfiled is a row when there is any, and absent when there is none", () => {
  it("lists it in the warn colours", () => {
    const { container } = render(<Distribution positions={WITH_UNFILED} mode="bucket" />);

    const row = screen.getByTestId("row-__unclassified__");
    expect(row).toHaveTextContent("1 个未分类");
    expect(row.className).toMatch(/warn/);
    expect(
      (container.querySelector("[data-slice='__unclassified__']") as SVGElement)
        .getAttribute("stroke"),
    ).toContain("warn");
  });

  it("has no row at all when everything is filed", () => {
    // Production's shape. An always-present row would only ever be visible
    // there, where every ticker is filed.
    render(
      <Distribution
        positions={[
          position({ ticker: "MSFT", bucket: "blue_chip", market_value: 6000 }),
          position({ ticker: "VTI", bucket: "broad", market_value: 4000 }),
        ]}
        mode="bucket"
      />,
    );

    expect(screen.queryByTestId("row-__unclassified__")).toBeNull();
    expect(screen.queryByText(/未分类/)).toBeNull();
  });
});

describe("a bucket nobody could price behaves like an account nobody could price", () => {
  // The account tab keeps such a row; the bucket tab was dropping it
  // entirely, because its rows were derived from priced totals only. "Same
  // row format as the account tab" has to mean the same treatment of the
  // case where there is nothing to price.
  const ALL_UNPRICED_BUCKET = [
    position({ ticker: "MSFT", bucket: "blue_chip", market_value: 6000, cost_basis: 5000, unrealized_pnl: 1000 }),
    position({
      ticker: "NOQUOTE", bucket: "china",
      price: null, price_as_of: null, price_age_days: null,
      market_value: null, unrealized_pnl: null, unrealized_pnl_pct: null,
    }),
  ];

  it("keeps the row, with a dash and no dot", () => {
    const { container } = render(<Distribution positions={ALL_UNPRICED_BUCKET} mode="bucket" />);

    const row = screen.getByTestId("row-china");
    expect(row).toBeInTheDocument();
    expect(row.querySelector("[data-share]")).toHaveTextContent("—");
    expect(row.querySelector("[data-dot]")).toBeNull();
    expect(container.querySelector("[data-slice='china']")).toBeNull();
  });

  it("does the same for an unfiled group with nothing priced", () => {
    const { container } = render(
      <Distribution
        positions={[
          position({ ticker: "MSFT", bucket: "blue_chip", market_value: 6000 }),
          position({
            ticker: "NOQUOTE", bucket: null,
            price: null, price_as_of: null, price_age_days: null,
            market_value: null, unrealized_pnl: null, unrealized_pnl_pct: null,
          }),
        ]}
        mode="bucket"
      />,
    );

    expect(screen.getByTestId("row-__unclassified__")).toBeInTheDocument();
    expect(container.querySelector("[data-slice='__unclassified__']")).toBeNull();
  });
});

describe("the unfiled row does not contradict itself", () => {
  it("counts the same positions in its label as in its count", () => {
    // The label said "1 个未分类" from the priced positions while the count
    // beside it said "2 个持仓" from all of them -- two numbers about one
    // group, on one row, disagreeing.
    render(
      <Distribution
        positions={[
          position({ ticker: "MSFT", bucket: "blue_chip", market_value: 6000 }),
          position({ ticker: "ARKG", bucket: null, market_value: 4000 }),
          position({
            ticker: "NOQUOTE", bucket: null,
            price: null, price_as_of: null, price_age_days: null,
            market_value: null, unrealized_pnl: null, unrealized_pnl_pct: null,
          }),
        ]}
        mode="bucket"
      />,
    );

    const row = screen.getByTestId("row-__unclassified__");
    const label = Number(/(\d+) 个未分类/.exec(row.textContent!)![1]);
    const count = Number(/(\d+) 个持仓/.exec(row.textContent!)![1]);

    expect(label).toBe(count);
  });
});

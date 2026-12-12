/**
 * Filing the ledger under buckets.
 *
 * Buckets are keyed on the TICKER, not on the lot and not on the trade, so
 * the backend cannot filter trades by one — the map has to be built here
 * and applied here. That is fine; what is not fine is building it from the
 * wrong set of lots.
 *
 * The default positions request returns ACTIVE lots. A ticker sold to zero
 * keeps every trade it ever had and loses its active lot, so a map built
 * the default way reports those rows as unfiled — for a ticker that has a
 * perfectly good bucket. That is the case these tests are mostly about.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { TradeFilters } from "@/app/trades/TradeFilters";

afterEach(cleanup);
import { readFileSync } from "node:fs";
import path from "node:path";

import type { Position, Trade } from "@/lib/api";
import { bucketMap, bucketOptions, filterByBucket, UNFILED } from "@/app/trades/buckets";

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAPL",
    account: "Chase",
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

function trade(over: Partial<Trade> = {}): Trade {
  return {
    id: "t1",
    ticker: "AAPL",
    account: "Chase",
    action: "buy",
    shares: 10,
    price: 100,
    fees: 0,
    trade_date: "2026-01-05",
    note: null,
    created_at: "2026-01-05T00:00:00Z",
    gross_amount: 1000,
    net_amount: 1000,
    cost_basis_per_share: null,
    realized_pnl: null,
    ...over,
  } as Trade;
}

describe("a ticker sold down to nothing keeps its bucket", () => {
  // KWEB has been fully sold: no shares left, so it is a CLOSED lot. Its
  // trades are still in the ledger and it is still filed under 中国.
  const positions = [
    position({ ticker: "AAPL", bucket: "blue_chip" }),
    position({ ticker: "KWEB", bucket: "china", current_shares: 0, status: "closed" }),
  ];
  const trades = [
    trade({ id: "a", ticker: "AAPL" }),
    trade({ id: "k", ticker: "KWEB", action: "sell" }),
  ];

  it("filters its trades under that bucket", () => {
    const map = bucketMap(positions);

    expect(filterByBucket(trades, map, "china").map((t) => t.id)).toEqual(["k"]);
  });

  it("does not report them as unfiled", () => {
    const map = bucketMap(positions);

    expect(filterByBucket(trades, map, UNFILED)).toEqual([]);
  });
});

describe("a ticker nobody has filed", () => {
  const positions = [position({ ticker: "AAPL", bucket: "blue_chip" })];
  const trades = [
    trade({ id: "a", ticker: "AAPL" }),
    trade({ id: "z", ticker: "ZZZZ" }),
  ];

  it("comes back under the unfiled filter", () => {
    const map = bucketMap(positions);

    expect(filterByBucket(trades, map, UNFILED).map((t) => t.id)).toEqual(["z"]);
  });

  it("is left alone when no bucket is asked for", () => {
    const map = bucketMap(positions);

    expect(filterByBucket(trades, map, undefined)).toHaveLength(2);
  });
});

describe("which bucket chips the bar is given", () => {
  // Derived from the ledger in hand, not from the seven slugs: a bucket
  // nothing was ever traded in is a chip that always returns nothing.
  const positions = [
    position({ ticker: "AAPL", bucket: "blue_chip" }),
    position({ ticker: "VTI", bucket: "broad" }),
  ];

  it("lists the buckets the ledger actually touches, in the owner's words", () => {
    const trades = [trade({ ticker: "AAPL" }), trade({ ticker: "VTI" })];

    expect(bucketOptions(trades, bucketMap(positions))).toEqual([
      { value: "broad", label: "宽基", count: 1 },
      { value: "blue_chip", label: "蓝筹", count: 1 },
    ]);
  });

  it("adds the unfiled option when something is unfiled", () => {
    const trades = [trade({ ticker: "AAPL" }), trade({ ticker: "ZZZZ" })];

    expect(bucketOptions(trades, bucketMap(positions))).toContainEqual({
      value: UNFILED,
      label: "未分类",
      count: 1,
    });
  });

  it("leaves it out entirely when nothing is unfiled", () => {
    // Production's shape: every ticker filed. An always-present "0 个未分类"
    // reads as a task to go and do something rather than as an empty filter,
    // and it is the only state a test can catch before production shows it.
    const trades = [trade({ ticker: "AAPL" }), trade({ ticker: "VTI" })];

    expect(bucketOptions(trades, bucketMap(positions)).map((o) => o.value))
      .not.toContain(UNFILED);
  });
});

describe("the trades page wires the map to every lot, not the active ones", () => {
  // The two halves above are each testable and each correct on their own.
  // What decides whether a sold-out ticker keeps its bucket is the ARGUMENT
  // the page passes — and nothing above can see that.
  const source = () =>
    readFileSync(path.join(process.cwd(), "app/trades/page.tsx"), "utf-8");

  it("asks for closed lots too", () => {
    expect(source()).toContain('fetchPositions({ status: "all" })');
  });

  it("hands the bar the bucket options it computed", () => {
    // The fourth wiring point in this round. Every part below it was green
    // while the bar received nothing.
    expect(source()).toMatch(/buckets=\{/);
    expect(source()).toContain("bucketOptions(");
  });

  it("still counts accounts from the active lots only", () => {
    // The other side of the same change. Account chips read "how many
    // positions do I hold here"; counting closed lots inflates every one of
    // them, and nothing on screen would say why.
    const src = source();

    expect(src).toMatch(/status === "active"/);
    // And there is still only one positions request: two would each pay the
    // cold start on a sleeping backend.
    expect(src.match(/fetchPositions\(/g)).toHaveLength(1);
  });
});

describe("the filter bar actually offers the buckets", () => {
  // The map, the predicate and the option list were all green while the bar
  // rendered no bucket control at all — the URL worked and nothing on
  // screen could reach it.
  const bar = (options: { value: string; label: string; count: number }[]) =>
    render(
      <TradeFilters
        query={{ page: 1, per: 50 }}
        accounts={[]}
        accountCounts={{}}
        shown={0}
        problem={null}
        buckets={options}
      />,
    );

  it("renders one chip per option, linking to that bucket", () => {
    bar([
      { value: "broad", label: "宽基", count: 3 },
      { value: "blue_chip", label: "蓝筹", count: 1 },
    ]);

    const chips = screen.getAllByTestId(/^bucket-chip-/);
    // Label and count read separately: the gap between them is a margin,
    // and textContent has no margins — asserting "宽基 3" would be
    // asserting a space that only exists on screen.
    expect(chips.map((c) => c.textContent)).toEqual(["全部", "宽基3", "蓝筹1"]);
    expect(chips[1]).toHaveAttribute("href", "/trades?bucket=broad");
  });

  it("marks the selected one, and 全部 when none is set", () => {
    bar([{ value: "broad", label: "宽基", count: 3 }]);
    expect(
      screen.getAllByTestId(/^bucket-chip-/).filter((c) => c.getAttribute("aria-current")),
    ).toHaveLength(1);
    expect(screen.getByTestId("bucket-chip-all")).toHaveAttribute("aria-current", "page");
  });

  it("renders no bucket control at all when there is nothing to file by", () => {
    // An empty ledger, or one whose tickers are all unknown: a lone "全部"
    // chip is a control that cannot do anything.
    bar([]);

    expect(screen.queryAllByTestId(/^bucket-chip-/)).toHaveLength(0);
  });
});

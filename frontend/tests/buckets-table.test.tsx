import { afterEach, describe, expect, it } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { BucketsTable } from "@/app/buckets/BucketsTable";
import { BucketDetail } from "@/app/buckets/BucketDetail";
import { summariseBuckets } from "@/app/buckets/summary";
import type { Position } from "@/lib/api";

// vitest.config sets globals: false, so testing-library never registers
// its own cleanup. Without this the previous test's DOM is still mounted
// and "assert this is absent" finds the last test's copy.
afterEach(cleanup);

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

describe("the buckets table", () => {
  it("shows each bucket's Chinese label and a link that filters positions", () => {
    const rows = [
      position({ ticker: "SPY", bucket: "broad", market_value: 300 }),
      position({ ticker: "KWEB", bucket: "china", market_value: 100 }),
    ];

    render(<BucketsTable summary={summariseBuckets(rows)} positions={rows} />);

    expect(screen.getByText("宽基")).toBeInTheDocument();
    expect(screen.getByText("中国")).toBeInTheDocument();
    // Two links carry the label -- the name opens the panel, the other
    // filters the positions page -- so both are matched exactly.
    expect(screen.getByRole("link", { name: "宽基" })).toHaveAttribute(
      "href",
      "/buckets?bucket=broad",
    );
    expect(
      screen.getByRole("link", { name: "在持仓页筛选 宽基 →" }),
    ).toHaveAttribute("href", "/positions?bucket=broad");
  });

  it("shows the unclassified line with its amount, outside the seven", () => {
    const rows = [
      position({ ticker: "SPY", bucket: "broad", market_value: 300 }),
      position({ ticker: "RKLB", bucket: null, market_value: 40 }),
      position({ ticker: "ASTS", bucket: null, market_value: 60 }),
    ];

    render(<BucketsTable summary={summariseBuckets(rows)} positions={rows} />);

    expect(screen.getByText("2 个未分类")).toBeInTheDocument();
    const row = screen.getByText("2 个未分类").closest("tr")!;
    expect(row).toHaveTextContent("$100.00");
    // It links somewhere useful rather than being a dead label -- the
    // point of showing it is that the owner can act on it. The mock renders
    // this as the two-item form; the component generalises the measure word
    // rather than hard-coding that one instance.
    expect(
      screen.getByRole("link", { name: "看看是哪几个 →" }),
    ).toHaveAttribute("href", "/positions?bucket=none");
  });

  it("says nothing about unclassified when everything is filed", () => {
    // Only asserting the line appears when there IS something unfiled
    // would pass an implementation that always renders it -- and "0 个未分类"
    // reads as a standing instruction to go and do something.
    const rows = [position({ ticker: "SPY", bucket: "broad", market_value: 300 })];
    render(<BucketsTable summary={summariseBuckets(rows)} positions={rows} />);

    expect(screen.queryByText(/未分类/)).not.toBeInTheDocument();
  });

  it("separates the seven-bucket subtotal from the unclassified amount", () => {
    // One number for each, never one number for both: the percentages are
    // of the seven, so a single total would not be the denominator of
    // anything on the page.
    const rows = [
      position({ ticker: "SPY", bucket: "broad", market_value: 300 }),
      position({ ticker: "RKLB", bucket: null, market_value: 100 }),
    ];
    render(<BucketsTable summary={summariseBuckets(rows)} positions={rows} />);

    // One cell holding both figures, which is the point: they are two
    // different quantities and neither stands in for the other.
    // One cell holds both figures -- two different quantities, neither
    // standing in for the other. Matched on the row's whole text because
    // JSX splits the cell across several text nodes.
    // On the caption now, not in the totals row: in a 13%-wide column the
    // split wrapped to three lines and pushed that row to 89px against the
    // table's 46px. Still two figures, never one.
    const caption = document.querySelector("caption")!;
    expect(caption).toHaveTextContent("$300.00");
    expect(caption).toHaveTextContent("未分类 $100.00");
  });
});

describe("the bucket detail", () => {
  it("lists the holdings and splits them by account", () => {
    const rows = [
      position({ ticker: "KWEB", account: "Roth A", bucket: "china", market_value: 60 }),
      position({ ticker: "KWEB", account: "Roth B", bucket: "china", market_value: 30 }),
      position({ ticker: "MCHI", account: "Roth A", bucket: "china", market_value: 10 }),
    ];

    render(<BucketDetail bucket="china" positions={rows} />);

    // The same ticker in two accounts is two rows, and that is the case
    // the account view cannot answer.
    expect(screen.getAllByText("KWEB")).toHaveLength(2);
    expect(screen.getByText("Roth B")).toBeInTheDocument();
    expect(screen.getByText("中国")).toBeInTheDocument();
  });
});

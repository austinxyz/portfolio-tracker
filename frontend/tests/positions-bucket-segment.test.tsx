/**
 * The bucket picker in the positions filter bar.
 *
 * Buckets shipped as a query parameter, then as a chip that only appeared
 * once a filter was already on. Both left the bucket as the one dimension
 * that could not be CHOSEN from the positions page.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { BucketSegment } from "@/app/positions/BucketSegment";
import { bucketsOf } from "@/app/buckets/summary";
import type { Position } from "@/lib/api";

afterEach(cleanup);

const COUNTS = { china: 4, broad: 6 };

function url(name: RegExp): URL {
  return new URL(screen.getByRole("link", { name }).getAttribute("href")!, "http://x");
}

describe("the bucket segment", () => {
  it("labels itself and names its first item 全部桶", () => {
    // The existing assertions match /全部/, which passes against both the
    // old 全部 and the new 全部桶 -- so the contract's wording had no
    // coverage at all. Exact strings here, on purpose.
    render(
      <BucketSegment buckets={["china"]} counts={COUNTS} total={33} carry={{}} />,
    );

    expect(screen.getByText("桶")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^全部桶/ })).toBeInTheDocument();
  });

  it("lists only the buckets that hold something", () => {
    // Listing all seven invites the reader to click into an empty table.
    // Same rule as the buckets view, which lists held buckets only.
    render(
      <BucketSegment buckets={["china", "broad"]} counts={COUNTS} total={33} carry={{}} />,
    );

    expect(screen.getByRole("link", { name: /中国/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /宽基/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /杠杆/ })).toBeNull();
  });

  it("offers 未分类 when there are unfiled positions", () => {
    render(
      <BucketSegment
        buckets={["china"]}
        counts={COUNTS}
        total={33}
        unclassified={2}
        carry={{}}
      />,
    );

    expect(url(/未分类/).searchParams.get("bucket")).toBe("none");
  });

  it("drops 未分类 when everything is filed", () => {
    // Production has all 27 tickers filed, so this is the live case. Only
    // asserting the presence above would pass for an always-rendered item.
    render(<BucketSegment buckets={["china"]} counts={COUNTS} total={33} carry={{}} />);

    expect(screen.queryByRole("link", { name: /未分类/ })).toBeNull();
  });

  it("marks the active bucket and only that one", () => {
    render(
      <BucketSegment
        buckets={["china", "broad"]}
        counts={COUNTS}
        total={33}
        active="china"
        carry={{}}
      />,
    );

    expect(screen.getByRole("link", { name: /中国/ })).toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: /宽基/ })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: /全部/ })).not.toHaveAttribute("aria-current");
  });

  it("marks 全部 when no bucket is filtered", () => {
    // The other half of the branch above. A ternary returning undefined on
    // both sides passes a test that only ever renders the filtered case.
    render(<BucketSegment buckets={["china"]} counts={COUNTS} total={33} carry={{}} />);

    expect(screen.getByRole("link", { name: /全部/ })).toHaveAttribute("aria-current");
  });

  it("全部 clears the bucket and keeps every other filter", () => {
    render(
      <BucketSegment
        buckets={["china"]}
        counts={COUNTS}
        total={33}
        active="china"
        carry={{ acct: "Roth A", q: "kw", guard: "flagged" }}
      />,
    );

    const u = url(/全部/);
    expect(u.searchParams.has("bucket")).toBe(false);
    expect(u.searchParams.get("acct")).toBe("Roth A");
    expect(u.searchParams.get("q")).toBe("kw");
    expect(u.searchParams.get("guard")).toBe("flagged");
  });
});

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

describe("choosing which buckets the segment offers", () => {
  it("keeps the canonical order rather than ordering by size", () => {
    // Ordering by count would reshuffle the filter bar as prices move,
    // so the same bucket sits somewhere different every time the page is
    // opened. The seven have a fixed order; held ones keep it.
    const { buckets } = bucketsOf([
      position({ bucket: "china" }),
      position({ bucket: "broad" }),
      position({ bucket: "broad" }),
      position({ bucket: "broad" }),
    ]);

    expect(buckets).toEqual(["broad", "china"]);
  });

  it("counts positions per bucket and the unfiled separately", () => {
    const { counts, unclassified } = bucketsOf([
      position({ bucket: "china" }),
      position({ bucket: "china" }),
      position({ bucket: null }),
    ]);

    expect(counts).toEqual({ china: 2 });
    expect(unclassified).toBe(1);
  });

  it("omits a bucket nothing is held in", () => {
    const { buckets } = bucketsOf([position({ bucket: "china" })]);

    expect(buckets).toEqual(["china"]);
  });
});

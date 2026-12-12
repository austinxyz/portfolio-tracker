/**
 * The day column on the two grouped views.
 *
 * "A position with no comparable day does not enter the total" is NOT
 * observable in the amount: its contribution is zero either way, so
 * skipping it and adding it as zero produce the same number. The count of
 * such positions is the only place the difference shows, which is why
 * every test here asserts it alongside the money.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { accountMoney } from "@/app/accounts/money";
import { summariseBuckets } from "@/app/buckets/summary";
import { BucketsTable as BucketsTableSync } from "@/app/buckets/BucketsTable";
import { AccountsTable } from "@/app/accounts/AccountsTable";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAAA",
    account: "Roth A",
    current_shares: 10,
    avg_cost: 30,
    cost_basis: 300,
    market_value: 400,
    unrealized_pnl: 100,
    unrealized_pnl_pct: 33.3,
    status: "active",
    price: 40,
    price_as_of: "2026-08-18",
    price_age_days: 0,
    bucket: "china",
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 39,
    prev_price_as_of: "2026-08-13",
    day_change: 10,
    day_change_pct: 2.5,
    ...over,
  } as Position;
}

const noDay = (over: Partial<Position> = {}) =>
  position({ prev_price: null, day_change: null, day_change_pct: null, ...over });

describe("per-account day aggregation", () => {
  it("adds the comparable ones and counts the rest", () => {
    const m = accountMoney([
      position({ day_change: 72.4 }),
      position({ day_change: -31.5 }),
      noDay(),
    ]);

    expect(m.dayChange).toBeCloseTo(40.9);
    // The load-bearing assertion. Treating the null as 0 yields 40.9 too.
    expect(m.count - m.dayComparable).toBe(1);
  });

  it("reports null, not zero, when nothing in the group is comparable", () => {
    const m = accountMoney([noDay(), noDay()]);

    expect(m.dayChange).toBeNull();
    expect(m.dayComparable).toBe(0);
  });
});

describe("per-bucket day aggregation", () => {
  it("adds the comparable ones and counts the rest", () => {
    const { buckets } = summariseBuckets([
      position({ bucket: "china", day_change: 72.4 }),
      position({ bucket: "china", day_change: -31.5 }),
      noDay({ bucket: "china" }),
    ]);

    expect(buckets[0].dayChange).toBeCloseTo(40.9);
    expect(buckets[0].count - buckets[0].dayComparable).toBe(1);
  });

  it("reports null, not zero, when nothing in the bucket is comparable", () => {
    const { buckets } = summariseBuckets([noDay({ bucket: "broad" })]);

    expect(buckets[0].dayChange).toBeNull();
    expect(buckets[0].dayComparable).toBe(0);
  });
});

describe("the two grouped tables both render the column", () => {
  // Two assertions, not one: the account view and the bucket view are
  // separate components over the same rule, and testing one of them lets
  // the other ship without the column at all.
  it("the bucket rows show the amount, with the count kept off the row", async () => {
    const { BucketsTable } = await import("@/app/buckets/BucketsTable");
    const rows = [
      position({ bucket: "china", day_change: 72.4 }),
      noDay({ bucket: "china" }),
    ];
    const summary = summariseBuckets(rows);

    const { container } = render(<BucketsTable summary={summary} positions={rows} />);
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='day']")!;

    expect(cell.textContent).toContain("72.40");
    // The count lives on the caption now -- three lines in this cell
    // measure 52px against the table's 46px, and only on the rows that
    // have all three.
    expect(cell.textContent).not.toContain("无对比日");
  });

  it("the bucket rows say nothing of the sort when every position is comparable", () => {
    // The negative half. Without it a note rendered unconditionally passes.
    const rows = [position({ bucket: "china", day_change: 72.4 })];
    const { container } = render(
      <BucketsTableSync summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='day']")!;

    expect(cell.textContent).not.toContain("无对比日");
  });

  it("the account rows show the amount, with the count kept off the row", async () => {
    const { AccountsTable } = await import("@/app/accounts/AccountsTable");
    render(
      <AccountsTable annual={null}
        accounts={[
          {
            id: "1",
            name: "Roth A",
            tax_type: "roth",
            position_count: 2,
            created_at: "2026-01-01T00:00:00Z",
          },
        ]}
        positions={[
          position({ account: "Roth A", day_change: 72.4 }),
          noDay({ account: "Roth A" }),
        ]}
      />,
    );
    const cell = document.querySelector("[data-account-row='Roth A'] [data-col='day']")!;

    expect(cell.textContent).toContain("72.40");
    expect(cell.textContent).not.toContain("无对比日");
  });

  it("a bucket with no comparable position shows a dash rather than zero", () => {
    const rows = [noDay({ bucket: "broad" })];
    const { container } = render(
      <BucketsTableSync summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='broad'] [data-col='day']")!;

    expect(cell.textContent).not.toContain("0.00");
  });
});

describe("the day percentage", () => {
  // Cost basis and prior-day market value both produce a number, and with
  // them equal the right denominator is indistinguishable from the wrong
  // one -- which is how a card in this repository once shipped measured
  // from the wrong basis. Every fixture here keeps the two apart.
  it("divides by the prior day's market value, not by cost", () => {
    const m = accountMoney([
      position({
        current_shares: 40,
        avg_cost: 50,
        cost_basis: 2000,
        prev_price: 100,
        day_change: 40,
      }),
    ]);

    expect(m.dayPct).toBeCloseTo((40 / 4000) * 100);
    expect(m.dayPct).not.toBeCloseTo((40 / 2000) * 100);
  });

  it("leaves the incomparable positions out of the denominator too", () => {
    // Numerator and denominator over the same set. Including the unfiled
    // one understates the percentage on every row, and an understated
    // percentage still reads as a perfectly ordinary number.
    // The second position carries a prev_price but no day_change. Today's
    // backend never emits that pair -- it nulls the price alongside the
    // change -- so a fixture with `prev_price: null` makes the filter
    // unfalsifiable: the incomparable row multiplies out to zero and the
    // denominator is the same either way.
    //
    // It is still a shape this component can receive. A frontend deployed
    // ahead of the backend saw exactly that class of skew earlier today,
    // and the type permits it. Pinning it here keeps numerator and
    // denominator over one set no matter what arrives.
    const m = accountMoney([
      position({ current_shares: 40, prev_price: 100, day_change: 40 }),
      noDay({ current_shares: 10, prev_price: 500, market_value: 5000 }),
    ]);

    expect(m.dayPct).toBeCloseTo((40 / 4000) * 100);
    expect(m.dayPct).not.toBeCloseTo((40 / 9000) * 100);
  });

  it("reports null rather than 0% when the denominator is zero", () => {
    const m = accountMoney([
      position({ current_shares: 0, prev_price: 100, day_change: 0 }),
    ]);

    expect(m.dayPct).toBeNull();
  });

  it("gives bucket rows the same percentage", () => {
    const { buckets } = summariseBuckets([
      position({
        bucket: "china",
        current_shares: 40,
        avg_cost: 50,
        cost_basis: 2000,
        prev_price: 100,
        day_change: 40,
      }),
    ]);

    expect(buckets[0].dayPct).toBeCloseTo((40 / 4000) * 100);
  });
});

describe("the day cell shows the percentage under the amount", () => {
  const priced = (over = {}) =>
    position({ current_shares: 40, prev_price: 100, day_change: 40, ...over });

  it("the bucket row stacks amount over percentage", () => {
    const rows = [priced({ bucket: "china" })];
    const { container } = render(
      <BucketsTableSync summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='day']")!;

    expect(cell.textContent).toContain("40.00");
    expect(cell.textContent).toContain("1.0%");
  });

  it("the account row does too", () => {
    render(
      <AccountsTable annual={null}
        accounts={[
          {
            id: "1",
            name: "Roth A",
            tax_type: "roth",
            position_count: 1,
            created_at: "2026-01-01T00:00:00Z",
          },
        ]}
        positions={[priced({ account: "Roth A" })]}
      />,
    );
    const cell = document.querySelector("[data-account-row='Roth A'] [data-col='day']")!;

    expect(cell.textContent).toContain("40.00");
    expect(cell.textContent).toContain("1.0%");
  });

  it("shows no percentage where there is no comparable day", () => {
    // The dash case. A percentage rendered from a null would print "NaN%"
    // or "0.0%", and the second reads as a flat day.
    const rows = [noDay({ bucket: "broad" })];
    const { container } = render(
      <BucketsTableSync summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='broad'] [data-col='day']")!;

    expect(cell.textContent).not.toContain("%");
    expect(cell.textContent).not.toContain("NaN");
  });
});

describe("the day cell stays at two lines", () => {
  it("shows amount over percentage and nothing else", () => {
    // Measured on /accounts in a real layout engine: 1 line 46px, 2 lines
    // 46px, 3 lines 52px -- and only the rows carrying all three, which
    // makes the table ragged. Merging the count onto the percentage line
    // was tried and does not fit either: 111px of text against 63px of
    // inner column width. So the count moved to the caption.
    const rows = [
      position({ bucket: "china", current_shares: 40, prev_price: 100, day_change: 40 }),
      noDay({ bucket: "china" }),
    ];
    const { container } = render(
      <BucketsTableSync summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='day']")!;

    expect(cell.textContent).toContain("%");
    expect(cell.textContent).not.toContain("无对比日");
    expect(cell.querySelectorAll("div")).toHaveLength(1);
  });
});

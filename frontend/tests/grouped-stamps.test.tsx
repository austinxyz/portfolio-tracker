/**
 * The date stamps above the two grouped tables.
 *
 * Both numbers on those tables are as-of something: 市值 is priced on some
 * day, 当日 compares two of them. Neither table said which, and the figures
 * look identical whether the quotes are today's or a week old — the same
 * reason the sidebar carries a quote stamp at all.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { groupStamps } from "@/app/groupStamps";
import { BucketsTable } from "@/app/buckets/BucketsTable";
import { AccountsTable } from "@/app/accounts/AccountsTable";
import { summariseBuckets } from "@/app/buckets/summary";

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
    prev_price: 9,
    prev_price_as_of: "2026-08-17",
    day_change: 10,
    day_change_pct: 11.1,
    ...over,
  } as Position;
}

const noDay = (over: Partial<Position> = {}) =>
  position({ prev_price: null, prev_price_as_of: null, day_change: null, ...over });

describe("the quote stamp for a whole table", () => {
  it("names the day when every quote is from it", () => {
    const { quote } = groupStamps([position(), position()]);

    expect(quote.asOf).toBe("2026-08-18");
    expect(quote.olderCount).toBe(0);
  });

  it("counts the older quotes rather than naming one day for all of them", () => {
    // A lone date is true only on the half of the value range where every
    // quote agrees, and reads exactly the same on the other half.
    const { quote } = groupStamps([
      position(),
      position({ price_as_of: "2026-08-11" }),
      position({ price_as_of: "2026-08-11" }),
    ]);

    expect(quote.asOf).toBe("2026-08-18");
    expect(quote.olderCount).toBe(2);
  });
});

describe("the day-comparison stamp", () => {
  it("names both days being compared", () => {
    const { day } = groupStamps([position(), noDay()]);

    expect(day).toEqual({ asOf: "2026-08-18", prevAsOf: "2026-08-17" });
  });

  it("treats a response that omits the field as no comparison at all", () => {
    // Found in a real browser, not by a test: the local backend was still
    // the build before `prev_price_as_of` existed, so the key was absent
    // rather than null. `!== null` admits undefined, and the caption read
    // "2026-08-11 比 undefined".
    //
    // This is a deploy-ordering hazard, not a curiosity: Vercel and Render
    // deploy independently, so a frontend that is ahead of the backend
    // sees exactly this response for as long as the gap lasts.
    const stale = [
      { ...position(), prev_price_as_of: undefined } as unknown as Position,
    ];

    expect(groupStamps(stale).day).toBeNull();
  });

  it("is null when nothing in the table has a comparable day", () => {
    // Not a pair of empty strings, and not one date on its own: the
    // rendered line has to say there was no comparison, not show a blank
    // where a date goes.
    const { day } = groupStamps([noDay(), noDay()]);

    expect(day).toBeNull();
  });
});

describe("both grouped tables carry the stamps", () => {
  it("the buckets table names the quote day and the compared days", () => {
    const { container } = render(
      <BucketsTable summary={summariseBuckets([position()])} positions={[position()]} />,
    );

    const caption = container.querySelector("caption")!;
    expect(caption.textContent).toContain("2026-08-18");
    expect(caption.textContent).toContain("2026-08-17");
  });

  it("the accounts table names them too", () => {
    const { container } = render(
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
        positions={[position()]}
      />,
    );

    const caption = container.querySelector("caption")!;
    expect(caption.textContent).toContain("2026-08-18");
    expect(caption.textContent).toContain("2026-08-17");
  });

  it("prints the older-quote count, not just a date", () => {
    // Asserting groupStamps().quote.olderCount only covers the helper. A
    // probe that deleted the count from the caption left every other test
    // in this file green -- the rendered sentence is where the claim is
    // made, so that is where it has to be pinned.
    const rows = [position(), position({ price_as_of: "2026-08-11" })];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );

    expect(container.querySelector("caption")!.textContent).toContain("1 个更旧");
  });

  it("says nothing of the sort when every quote is from the same day", () => {
    const rows = [position(), position()];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );

    expect(container.querySelector("caption")!.textContent).not.toContain("更旧");
  });

  it("says so plainly when no day can be compared", () => {
    const { container } = render(
      <BucketsTable summary={summariseBuckets([noDay()])} positions={[noDay()]} />,
    );

    expect(container.querySelector("caption")!.textContent).toContain("无可比");
  });
});

describe("the stamp carries the incomparable count", () => {
  // Moved off the rows to keep the day cell at two lines: measured, three
  // lines make a row 52px against the table's 46px, and only the rows that
  // have all three. Table-level loses which group, and keeps the fact
  // observable at all -- skipping an incomparable position and adding it
  // as zero produce the same money either way.
  it("names how many positions have no comparable day", () => {
    const rows = [position(), noDay(), noDay()];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );

    expect(container.querySelector("caption")!.textContent).toContain("2 无对比日");
  });

  it("says nothing of the sort when every position has one", () => {
    const rows = [position(), position()];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );

    expect(container.querySelector("caption")!.textContent).not.toContain("无对比日");
  });

  it("keeps the day cell to at most two lines", () => {
    const rows = [
      position({ bucket: "china", current_shares: 40, prev_price: 100, day_change: 40 }),
      noDay({ bucket: "china" }),
    ];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='day']")!;

    expect(cell.querySelectorAll("div")).toHaveLength(1);
    expect(cell.textContent).not.toContain("无对比日");
  });
});

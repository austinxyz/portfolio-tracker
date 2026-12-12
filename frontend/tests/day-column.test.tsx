/**
 * The 当日 column on the positions table, and the grouping of 需要注意.
 *
 * Two things here are easy to get wrong in a way that still looks right.
 *
 * The column's third state is a position with no comparable prior day. It
 * must read as an em dash and must stay out of the footer total. Asserting
 * only the dash leaves a version that prints "—" and quietly adds 0 to the
 * sum, which is a claim that the position did not move.
 *
 * The panel groups by guard severity BEFORE ordering by the day's move. A
 * flat sort by absolute change looks almost identical on most data and sinks
 * the one row the panel exists for: a holding below its stop that barely
 * moved today.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import type { Position } from "@/lib/api";
import { PositionsTable } from "@/app/positions/PositionsTable";
import { Alerts } from "@/app/overview/Alerts";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "NVDA",
    account: "Roth IRA",
    current_shares: 40,
    avg_cost: 412.5,
    cost_basis: 16500,
    market_value: 28164,
    unrealized_pnl: 11664,
    unrealized_pnl_pct: 70.7,
    status: "active",
    price: 704.1,
    price_as_of: "2026-08-11",
    price_age_days: 0,
    bucket: null,
    stop: 620,
    target1: 880,
    target2: null,
    opening_date: null,
    prev_price: 702.29,
    prev_price_as_of: "2026-08-13",
    day_change: 72.4,
    day_change_pct: 2.62,
    ...over,
  };
}

function dayCellOf(container: HTMLElement, ticker: string): HTMLElement {
  const row = within(container).getByText(ticker).closest("tr")!;
  return row.querySelector("[data-col='day']") as HTMLElement;
}

describe("the 当日 column", () => {
  it("sits between 现价 and 市值", () => {
    const { container } = render(<PositionsTable positions={[position()]} />);
    const heads = Array.from(container.querySelectorAll("thead th")).map(
      (th) => th.textContent,
    );
    expect(heads).toContain("当日");
    expect(heads.indexOf("当日")).toBe(heads.indexOf("现价") + 1);
    expect(heads.indexOf("市值")).toBe(heads.indexOf("当日") + 1);
  });

  it("shows a gain with its percentage", () => {
    const { container } = render(<PositionsTable positions={[position()]} />);
    const cell = dayCellOf(container, "NVDA");
    expect(cell.textContent).toContain("+$72.40");
    expect(cell.textContent).toContain("+2.6%");
    expect(cell.className).toContain("text-gain");
  });

  it("shows a loss in the loss token", () => {
    const { container } = render(
      <PositionsTable
        positions={[position({ day_change: -31.5, day_change_pct: -0.77 })]}
      />,
    );
    const cell = dayCellOf(container, "NVDA");
    expect(cell.textContent).toContain("−$31.50");
    expect(cell.className).toContain("text-loss");
  });

  it("shows an em dash when there is no comparable prior day", () => {
    const { container } = render(
      <PositionsTable
        positions={[
          position({ prev_price: null, day_change: null, day_change_pct: null }),
        ]}
      />,
    );
    const cell = dayCellOf(container, "NVDA");
    expect(cell.textContent).toBe("—");
    expect(cell.textContent).not.toContain("$");
  });
});

describe("the 当日 footer total", () => {
  it("adds up the rows that have a day figure", () => {
    const { container } = render(
      <PositionsTable
        positions={[
          position({ ticker: "AAAA", day_change: 72.4 }),
          position({ ticker: "BBBB", day_change: -31.5 }),
        ]}
      />,
    );
    const foot = container.querySelector("tfoot [data-col='day']")!;
    expect(foot.textContent).toContain("+$40.90");
  });

  it("leaves a row with no comparable day out of that total", () => {
    // Both halves in one case on purpose. A version that renders the dash
    // and still adds 0 passes the display assertion on its own, and 0 is
    // exactly the value that hides in a sum.
    const { container } = render(
      <PositionsTable
        positions={[
          position({ ticker: "AAAA", day_change: 72.4 }),
          position({
            ticker: "CCCC",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
        ]}
      />,
    );

    expect(dayCellOf(container, "CCCC").textContent).toBe("—");
    const foot = container.querySelector("tfoot [data-col='day']")!;
    expect(foot.textContent).toContain("+$72.40");
  });

  it("says how many rows the day total left out", () => {
    // Without this the exclusion is unobservable. A null row contributes 0
    // to a sum either way, so "+$72.40" is the same number whether the row
    // was skipped or added as zero -- a mutation probe treating null as 0
    // left every other case in this file green. The count is the only place
    // the difference shows, and it mirrors the 缺报价 note already in this
    // footer.
    const { container } = render(
      <PositionsTable
        positions={[
          position({ ticker: "AAAA", day_change: 72.4 }),
          position({
            ticker: "CCCC",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
        ]}
      />,
    );
    const foot = container.querySelector("tfoot [data-col='day']")!;
    expect(foot.textContent).toContain("1 无对比日");
  });

  it("says nothing of the sort when every row has one", () => {
    const { container } = render(
      <PositionsTable positions={[position({ ticker: "AAAA", day_change: 72.4 })]} />,
    );
    const foot = container.querySelector("tfoot [data-col='day']")!;
    expect(foot.textContent).not.toContain("无对比日");
  });

  it("shows a dash rather than zero when no row has a day figure", () => {
    const { container } = render(
      <PositionsTable
        positions={[
          position({
            ticker: "CCCC",
            prev_price: null,
            prev_price_as_of: null,
            day_change: null,
            day_change_pct: null,
          }),
        ]}
      />,
    );
    const foot = container.querySelector("tfoot [data-col='day']")!;
    expect(foot.textContent).toBe("—");
    expect(foot.textContent).not.toContain("$0.00");
  });
});

describe("需要注意 groups before it orders", () => {
  /** Below its stop, and barely moved. */
  const below = position({
    ticker: "AAAA",
    price: 27.0,
    stop: 28.0,
    target1: null,
    day_change: -31.5,
  });
  /** Approaching its target, and moved an order of magnitude more. */
  const nearTarget = position({
    ticker: "BBBB",
    price: 860,
    stop: null,
    target1: 880,
    day_change: 914.0,
  });
  const nearStop = position({
    ticker: "EEEE",
    price: 645,
    stop: 620,
    target1: null,
    day_change: -120.75,
  });

  function tickerOrder(container: HTMLElement): string[] {
    return Array.from(container.querySelectorAll("[data-alert-ticker]")).map(
      (n) => n.getAttribute("data-alert-ticker")!,
    );
  }

  it("puts a below-stop holding ahead of a bigger mover that is merely近", () => {
    // Passed in the order that would survive a flat sort by absolute change,
    // so the assertion fails if the grouping is dropped.
    const { container } = render(<Alerts positions={[nearTarget, below]} />);
    expect(tickerOrder(container)).toEqual(["AAAA", "BBBB"]);
  });

  it("labels the two groups", () => {
    const { container } = render(<Alerts positions={[nearTarget, below]} />);
    expect(container.textContent).toContain("跌破 STOP");
    expect(container.textContent).toContain("接近 STOP / TARGET");
  });

  it("orders within a group by the size of the move, either direction", () => {
    const { container } = render(<Alerts positions={[nearStop, nearTarget]} />);
    expect(tickerOrder(container)).toEqual(["BBBB", "EEEE"]);
  });

  it("keeps a flagged holding that has no day figure at all", () => {
    // Its guard fired; that is the reason this panel exists. Sorting must
    // not double as filtering.
    const noDay = position({
      ticker: "DDDD",
      price: 860,
      stop: null,
      target1: 880,
      prev_price: null,
      prev_price_as_of: null,
      day_change: null,
      day_change_pct: null,
    });
    const { container } = render(<Alerts positions={[noDay, nearTarget]} />);
    expect(tickerOrder(container)).toContain("DDDD");
  });

  it("still keeps unquoted holdings out of the panel", () => {
    const unquoted = position({
      ticker: "ZZZZ",
      price: null,
      market_value: null,
      day_change: null,
    });
    render(<Alerts positions={[unquoted]} />);
    expect(screen.queryByText(/ZZZZ/)).toBeNull();
  });
});

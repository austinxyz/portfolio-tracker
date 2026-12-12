/**
 * The date stamp beside the day's P&L.
 *
 * This is the one element on the overview that cannot be dropped as
 * decoration. The normal state and the stale state produce numbers that look
 * exactly alike — a Monday morning showing Friday's close against Thursday's
 * is indistinguishable from a live figure — so the stamp is the only thing on
 * screen that says which two days were compared.
 *
 * The threshold is deliberately read from STALE_AFTER_DAYS rather than
 * written as a literal: the sidebar's quote stamp already owns a definition
 * of "old", and two definitions disagreeing would be worse than no indicator.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import type { PortfolioSummary } from "@/lib/api";
import { DayStamp } from "@/app/overview/DayStamp";
import { SummaryCards } from "@/app/overview/SummaryCards";
import { STALE_AFTER_DAYS } from "@/app/tokens";

afterEach(cleanup);

/** A date STALE_AFTER_DAYS-relative to a fixed "today", so that flipping the
 * constant moves these dates with it. A literal in the implementation makes
 * the stale case disagree with the test rather than track it. */
const TODAY = "2026-08-14";

function daysBefore(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - n);
  return d.toISOString().slice(0, 10);
}

const summary = (over: Partial<PortfolioSummary> = {}): PortfolioSummary => ({
  total_market_value: 546770.77,
  total_cost_basis: 341567.19,
  total_unrealized_pnl: 205203.58,
  positions_missing_price: 0,
  day_change: 1284.3,
  day_change_pct: 0.23,
  positions_with_day_data: 25,
  positions_up: 18,
  positions_down: 7,
  day_as_of: TODAY,
  day_prev_as_of: "2026-08-13",
  ...over,
});

describe("the day card on the overview", () => {
  it("shows the day's P&L with the up/down split beside it", () => {
    const { container } = render(
      <SummaryCards
        summary={summary()}
        positionCount={27}
        annual={null}
        today={TODAY}
      />,
    );
    const day = container.querySelector("[data-card='day']");

    expect(day).toBeTruthy();
    expect(day!.textContent).toContain("当日盈亏");
    expect(day!.textContent).toContain("+$1,284.30");
    expect(day!.textContent).toContain("18 涨 / 7 跌");
  });

  it("carries the stamp on its own basis line", () => {
    // The stamp belongs to the day figure, not to the page: the other groups
    // are measured against cost and against the year-start mark, neither of
    // which depends on which two trading days these are.
    render(
      <SummaryCards
        summary={summary()}
        positionCount={27}
        annual={null}
        today={TODAY}
      />,
    );
    expect(screen.getByTestId("day-stamp")).toHaveTextContent("收盘 vs");
  });
});

describe("day stamp — no comparable prior day", () => {
  /** What a brand-new deployment looks like: one trading day in the price
   * table and nothing to measure it against. */
  const EMPTY: Partial<PortfolioSummary> = {
    day_change: null,
    day_change_pct: null,
    positions_with_day_data: 0,
    positions_up: 0,
    positions_down: 0,
    day_as_of: null,
    day_prev_as_of: null,
  };

  it("says why instead of naming two days", () => {
    render(<DayStamp dayAsOf={null} dayPrevAsOf={null} today={TODAY} />);
    expect(screen.getByTestId("day-stamp")).toHaveTextContent(
      "无可比的前一个交易日",
    );
  });

  it("shows a dash for the figure, never $0.00", () => {
    // $0.00 is a claim that the market was flat. "There is no yesterday in
    // the table" is not that claim, and the two must not look alike.
    const { container } = render(
      <SummaryCards
        summary={summary(EMPTY)}
        positionCount={27}
        annual={null}
        today={TODAY}
      />,
    );
    const day = container.querySelector("[data-card='day']");

    expect(day!.textContent).toContain("—");
    expect(day!.textContent).not.toContain("$0.00");
    expect(day!.textContent).not.toContain("0 涨 / 0 跌");
  });
});

describe("day stamp — stale state", () => {
  const STALE_AS_OF = daysBefore(TODAY, STALE_AFTER_DAYS + 3);
  const STALE_PREV = daysBefore(TODAY, STALE_AFTER_DAYS + 4);

  it("changes colour and says how many days back the close is", () => {
    render(
      <DayStamp dayAsOf={STALE_AS_OF} dayPrevAsOf={STALE_PREV} today={TODAY} />,
    );
    const stamp = screen.getByTestId("day-stamp");

    expect(stamp).toHaveTextContent(`${STALE_AFTER_DAYS + 3} 天前`);
    expect(stamp.className).toContain("text-warn-fg");
  });

  it("still names both days it compared", () => {
    render(
      <DayStamp dayAsOf={STALE_AS_OF} dayPrevAsOf={STALE_PREV} today={TODAY} />,
    );
    const stamp = screen.getByTestId("day-stamp");

    expect(stamp).toHaveTextContent(STALE_AS_OF);
    expect(stamp).toHaveTextContent("收盘 vs");
  });

  it("leaves the figure itself on screen", () => {
    // Half of this requirement is the half easily lost: an existing
    // requirement already refused a server-side freshness threshold, and
    // blanking the card here would smuggle one back in on the client. Stale
    // means labelled, not withheld.
    const { container } = render(
      <SummaryCards
        summary={summary({ day_as_of: STALE_AS_OF, day_prev_as_of: STALE_PREV })}
        positionCount={27}
        annual={null}
        today={TODAY}
      />,
    );
    const day = container.querySelector("[data-card='day']");

    expect(day!.textContent).toContain("+$1,284.30");
    expect(day!.textContent).toContain("18 涨 / 7 跌");
  });
});

describe("day stamp — normal state", () => {
  it("names both days it compared and carries no stale marker", () => {
    render(<DayStamp dayAsOf={TODAY} dayPrevAsOf="2026-08-13" today={TODAY} />);
    const stamp = screen.getByTestId("day-stamp");

    expect(stamp).toHaveTextContent("2026-08-14");
    expect(stamp).toHaveTextContent("收盘 vs");
    expect(stamp).toHaveTextContent("08-13");
    expect(stamp.textContent).not.toMatch(/天前/);
  });

  it("uses the console's muted token, not a stale one", () => {
    // Asserted on the class list rather than a data-* hook: the tokens are
    // the contract with globals.css, and a data attribute would let the
    // colour drift while the test stayed green.
    render(<DayStamp dayAsOf={TODAY} dayPrevAsOf="2026-08-13" today={TODAY} />);
    const stamp = screen.getByTestId("day-stamp");

    expect(stamp.className).toContain("text-muted");
    expect(stamp.className).not.toContain("text-warn-fg");
  });

  it("is still normal at exactly STALE_AFTER_DAYS old", () => {
    // The boundary, not the middle of the range: "older than" and "at least"
    // differ by exactly this case and produce plausible labels either way.
    render(
      <DayStamp
        dayAsOf={daysBefore(TODAY, STALE_AFTER_DAYS)}
        dayPrevAsOf={daysBefore(TODAY, STALE_AFTER_DAYS + 1)}
        today={TODAY}
      />,
    );
    const stamp = screen.getByTestId("day-stamp");

    expect(stamp.textContent).not.toMatch(/天前/);
    expect(stamp.className).not.toContain("text-warn-fg");
  });
});

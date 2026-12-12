/**
 * The overview page: three cards, the per-account bars, and the alerts.
 *
 * Two of these deliberately assert an absence.
 *
 * "No 已实现" is load-bearing because the design source shows a fourth card,
 * a split bar, a fourth stat and a whole tab for it. The backend has no such
 * number, so every one of those is a visible difference from the mock —
 * written down here so it reads as a boundary rather than as unfinished
 * work.
 *
 * "No tax_type" is the same shape: the design shows a pill, and getting it
 * would mean calling GET /api/accounts, whose response deliberately carries
 * no amounts so that listing accounts does not cost one price lookup per
 * lot. The bars are computed from the positions already on hand instead.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import type { Position, PortfolioSummary } from "@/lib/api";
import { SummaryCards } from "@/app/overview/SummaryCards";
import { Distribution } from "@/app/overview/Distribution";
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

const summary = (over: Partial<PortfolioSummary> = {}): PortfolioSummary => ({
  total_market_value: 132481.6,
  total_cost_basis: 104220,
  total_unrealized_pnl: 28261.6,
  positions_missing_price: 0,
  day_change: 412.8,
  day_change_pct: 0.31,
  positions_with_day_data: 6,
  positions_up: 4,
  positions_down: 2,
  day_as_of: "2026-08-11",
  day_prev_as_of: "2026-08-10",
  ...over,
});

const TODAY = "2026-08-11";

describe("summary cards", () => {
  // The current-state group. The annual pair beside it answers a different
  // question against a different basis and is covered in annual-cards.test.
  // These cases pass `annual={null}`, which renders the annual group as
  // unavailable and leaves this group untouched -- the separation these
  // assertions rely on.
  it("shows six cards in one row, in the mock's order", () => {
    // Was "three in the current group, not the design's four". The groups
    // are gone; what is pinned now is the whole row, because the order is
    // the only thing left grouping like with like.
    const { container } = render(
      <SummaryCards summary={summary()} positionCount={6} annual={null} today={TODAY} />,
    );
    const ids = [...container.querySelectorAll("[data-card]")].map((c) =>
      c.getAttribute("data-card"),
    );
    expect(ids).toEqual([
      "day",
      "market",
      "cost",
      "unrealized",
      "annual",
      "taxable",
    ]);
  });

  it("labels them 市值 / 成本 / 未实现盈亏", () => {
    render(<SummaryCards summary={summary()} positionCount={6} annual={null} today={TODAY} />);
    expect(screen.getByText("市值")).toBeInTheDocument();
    expect(screen.getByText("成本")).toBeInTheDocument();
    expect(screen.getByText("未实现盈亏")).toBeInTheDocument();
  });

  it("says nothing about realised P&L on the three cost-basis cards", () => {
    // Scoped to those three cards now. Realised IS reported, on the two
    // cards to their right and against two other bases -- different
    // questions, which is exactly why they are separate cards.
    const { container } = render(
      <SummaryCards summary={summary()} positionCount={6} annual={null} today={TODAY} />,
    );
    const current = ["market", "cost", "unrealized"]
      .map((id) => container.querySelector(`[data-card='${id}']`)!.textContent)
      .join(" ");
    expect(current).not.toMatch(/已实现/);
  });

  it("warns that the totals understate when quotes are missing", () => {
    render(
      <SummaryCards
        summary={summary({ positions_missing_price: 3 })}
        positionCount={6}
        annual={null}
        today={TODAY}
      />,
    );
    const warnings = screen.getAllByText(/缺报价/);
    expect(warnings.length).toBeGreaterThan(0);
    expect(warnings[0]).toHaveTextContent(/3/);
    expect(warnings[0]).toHaveTextContent(/低估/);
  });

  it("says nothing of the sort when every position is quoted", () => {
    const { container } = render(
      <SummaryCards
        summary={summary({ positions_missing_price: 0 })}
        positionCount={6}
        annual={null}
        today={TODAY}
      />,
    );
    expect(container.textContent).not.toMatch(/缺报价/);
    expect(container.textContent).not.toMatch(/低估/);
  });
});

describe("per-account bars", () => {
  const positions = [
    position({ ticker: "NVDA", account: "Roth IRA", market_value: 30000, cost_basis: 20000 }),
    position({ ticker: "AVGO", account: "Roth IRA", market_value: 10000, cost_basis: 10000 }),
    position({ ticker: "AAPL", account: "Chase", market_value: 60000, cost_basis: 50000 }),
  ];

  it("gives each account one row", () => {
    const { container } = render(<Distribution positions={positions} mode="account" />);
    expect(container.querySelectorAll("[data-testid^='row-']")).toHaveLength(2);
  });

  it("sizes the bar by the account's share of total market value", () => {
    const { container } = render(<Distribution positions={positions} mode="account" />);
    const roth = container.querySelector('[data-testid="row-Roth IRA"] [data-bar]') as HTMLElement;
    // 40,000 of 100,000
    expect(roth.style.width).toBe("40%");
  });

  it("counts the positions in each account", () => {
    render(<Distribution positions={positions} mode="account" />);
    const roth = screen.getByTestId("row-Roth IRA");
    expect(roth).toHaveTextContent("2 个持仓");
  });

  it("leaves unquoted positions out of the account's value", () => {
    const withGap = [
      ...positions,
      position({ ticker: "KWEB", account: "Chase", market_value: null, cost_basis: 5000 }),
    ];
    const { container } = render(<Distribution positions={withGap} mode="account" />);
    const chase = container.querySelector('[data-testid="row-Chase"]')!;
    // Still 60,000 -- the unquoted lot contributes nothing rather than 0.
    expect(chase).toHaveTextContent("60,000");
  });

  it("shows no tax_type pill, which would cost another endpoint", () => {
    const { container } = render(<Distribution positions={positions} mode="account" />);
    expect(container.textContent).not.toMatch(/免税|应税|递延/);
  });
});

describe("alerts", () => {
  it("flags a position trading below its stop", () => {
    render(<Alerts positions={[position({ price: 600, stop: 620 })]} />);
    expect(screen.getByText(/跌破 stop/)).toBeInTheDocument();
  });

  it("flags one approaching its target", () => {
    render(<Alerts positions={[position({ price: 830, stop: null, target1: 880 })]} />);
    // The phrase appears in both the headline and the sentence under it,
    // so match the headline specifically rather than counting occurrences.
    expect(screen.getByText("NVDA · 接近 target")).toBeInTheDocument();
  });

  it("stays quiet about a position sitting inside its band", () => {
    const { container } = render(
      <Alerts positions={[position({ price: 704.1, stop: 400, target1: 2000 })]} />,
    );
    expect(container.textContent).not.toMatch(/跌破|接近/);
  });

  it("renders nothing at all when there is nothing to say", () => {
    const { container } = render(
      <Alerts positions={[position({ stop: null, target1: null, target2: null })]} />,
    );
    expect(container.innerHTML).toBe("");
  });

  it("cannot judge a position with no quote, and says so instead of guessing", () => {
    const { container } = render(
      <Alerts positions={[position({ price: null, market_value: null, stop: 620 })]} />,
    );
    expect(container.textContent).not.toMatch(/跌破|接近/);
  });
});

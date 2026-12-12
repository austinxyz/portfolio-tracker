/**
 * Six cards in one row, each stating its own measurement basis.
 *
 * The four group headings are gone. They were the thing carrying the basis
 * labels, so the labels move INTO the cards — the requirement was never
 * "group the cards", it was "the reader can tell what each number is
 * measured against".
 *
 * That distinction is not academic. The annual figure and the taxable one
 * were equal on every single position in production until EBAY got its
 * broker acquisition cost, at which point they differed by $17,100. For all
 * the time before that, nothing on the page could have told them apart.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { AnnualPerformance, PortfolioSummary } from "@/lib/api";
import { SummaryCards } from "@/app/overview/SummaryCards";

afterEach(cleanup);

const SUMMARY: PortfolioSummary = {
  total_market_value: 129014.55,
  total_cost_basis: 104335,
  total_unrealized_pnl: 24679.55,
  positions_missing_price: 0,
  day_change: -37.65,
  day_change_pct: -0.03,
  positions_with_day_data: 9,
  positions_up: 5,
  positions_down: 4,
  day_as_of: "2026-08-11",
  day_prev_as_of: "2026-08-10",
};

const ANNUAL: AnnualPerformance = {
  realized: 7234.24,
  unrealized: 19000.0,
  total: 46053.49,
  starting_value: 180000.0,
  flow_cash: -20000.0,
  flow_vested: 8000.0,
  flow_net: -12000.0,
  reconcile_start: 180000.0,
  reconcile_flow: -12000.0,
  reconcile_ledger: 30000.0,
  reconcile_excluded: 0,
  sales_without_basis: 0,
  taxable_realized: 1292,
  taxable_non_acquisition_basis: 0,
  taxable_sales_without_basis: 0,
  taxable_sales_counted: 3,
  by_account: [],
  by_bucket: [],
};

const view = () =>
  render(
    <SummaryCards
      summary={SUMMARY}
      positionCount={9}
      annual={ANNUAL}
      today="2026-08-11"
    />,
  );

describe("the six cards", () => {
  it("renders six, not four groups", () => {
    const { container } = view();

    expect(container.querySelectorAll("[data-card]")).toHaveLength(6);
  });

  it("gives every card a basis line", () => {
    const { container } = view();

    const withoutBasis = Array.from(container.querySelectorAll("[data-card]"))
      .filter((c) => c.querySelector("[data-basis]") === null);

    expect(withoutBasis).toHaveLength(0);
  });

  it("gives the annual card and the taxable card DIFFERENT basis text", () => {
    // The load-bearing assertion of this group. "Every card has a basis" is
    // satisfied by two cards carrying the same sentence, and two identical
    // sentences over two different measurements is exactly the failure this
    // round exists to prevent.
    const { container } = view();
    const basisOf = (label: string) =>
      Array.from(container.querySelectorAll("[data-card]"))
        .find((c) => c.textContent?.includes(label))!
        .querySelector("[data-basis]")!.textContent;

    expect(basisOf("今年")).toContain("对年初市价");
    expect(basisOf("应税已实现")).toContain("对取得成本");
    expect(basisOf("今年")).not.toBe(basisOf("应税已实现"));
  });

  it("keeps the two realised figures on two cards, each with its own number", () => {
    // Merging them would force a choice between dropping a basis and
    // printing one basis's number under the other's caption.
    view();

    expect(screen.getByText("今年")).toBeInTheDocument();
    expect(screen.getByText("应税已实现")).toBeInTheDocument();
    // 今年 carries the annual TOTAL (realised plus unrealised, against the
    // year-start mark); 应税已实现 carries realised only, against acquisition
    // cost, taxable accounts only. Two bases, two scopes, two numbers.
    expect(screen.getByText(/46,053\.49/)).toBeInTheDocument();
    expect(screen.getByText(/1,292\.00/)).toBeInTheDocument();
  });
});

describe("the basis survives the annual endpoint refusing", () => {
  // Found in a browser at 390, not in a test: with /annual returning 409
  // (no year-start baseline for some lot) both cards fell back to a message
  // and dropped their basis line entirely. That is the one state a local
  // deployment is actually in, and it is the state where the reader has
  // least context -- a card that says "算不出" without saying what it was
  // going to measure leaves nothing to tell the two of them apart.
  it("still names both bases, and names them differently", () => {
    const { container } = render(
      <SummaryCards
        summary={SUMMARY}
        positionCount={9}
        annual={new Error("409")}
        today="2026-08-11"
      />,
    );
    const basisOf = (id: string) =>
      container.querySelector(`[data-card='${id}'] [data-basis]`)?.textContent;

    expect(basisOf("annual")).toContain("对年初市价");
    expect(basisOf("taxable")).toContain("对取得成本");
    expect(basisOf("annual")).not.toBe(basisOf("taxable"));
  });
});

describe("no card says the same thing twice", () => {
  // The basis line was seeded by copying each card's existing hint, and on
  // two of them the copy was the whole hint: "17 个持仓" and "含所有历史买入"
  // each printed twice on one card. Measured in a browser, not asserted --
  // which is why this case exists now.
  it("never repeats a card's basis inside its own hint", () => {
    const { container } = view();

    const repeated = [...container.querySelectorAll("[data-card]")]
      .map((c) => ({
        id: c.getAttribute("data-card"),
        basis: c.querySelector("[data-basis]")?.textContent?.trim() ?? "",
        hint: c.querySelector("[data-hint]")?.textContent?.trim() ?? "",
      }))
      .filter((c) => c.basis !== "" && c.hint.includes(c.basis));

    expect(repeated).toEqual([]);
  });
});

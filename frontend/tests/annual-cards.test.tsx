import { describe, expect, it, afterEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { SummaryCards } from "../app/overview/SummaryCards";
import { NO_VALUE } from "../app/format";
import type { AnnualPerformance, PortfolioSummary } from "../lib/api";

// globals is false in vitest.config, so testing-library's automatic cleanup
// never registers and the previous test's DOM is still mounted when the next
// one queries. "assert this element is absent" then finds the one the last
// case left behind.
afterEach(cleanup);

const SUMMARY: PortfolioSummary = {
  total_market_value: 198000.0,
  total_cost_basis: 351204.88,
  total_unrealized_pnl: 61675.26,
  positions_missing_price: 0,
  day_change: 1284.3,
  day_change_pct: 0.23,
  positions_with_day_data: 25,
  positions_up: 18,
  positions_down: 7,
  day_as_of: "2026-08-14",
  day_prev_as_of: "2026-08-13",
};

// The figures RECONCILE EXACTLY:
//   198,000.00 - 180,000.00 - (-12,000.00) = 30,000.00
// A fixture carrying a residual of its own would put every case below off
// by it, and the residual arithmetic would read as a rounding problem.
const ANNUAL: AnnualPerformance = {
  realized: 11000.0,
  unrealized: 19000.0,
  total: 30000.0,
  starting_value: 180000.0,
  sales_without_basis: 0,
  flow_cash: -20000.0,
  flow_vested: 8000.0,
  flow_net: -12000.0,
  reconcile_start: 180000.0,
  reconcile_flow: -12000.0,
  reconcile_ledger: 30000.0,
  reconcile_excluded: 0,
  taxable_realized: 11000.0,
  taxable_non_acquisition_basis: 5,
  taxable_sales_without_basis: 4,
  taxable_sales_counted: 12,
  by_account: [],
  by_bucket: [],
};

function view(
  annual: AnnualPerformance | Error | null = ANNUAL,
  summary: PortfolioSummary = SUMMARY,
) {
  return render(
    <SummaryCards
      summary={summary}
      positionCount={33}
      annual={annual}
      today="2026-08-14"
    />,
  );
}

/** The annual card's own DOM, so nothing matches a neighbour's text. */
function annualCard(container: HTMLElement) {
  return container.querySelector("[data-card='annual']") as HTMLElement;
}

/** An amount that pushes the residual past 0.1% of the year-start value. */
function withResidual(amount: number): PortfolioSummary {
  return { ...SUMMARY, total_market_value: SUMMARY.total_market_value + amount };
}

describe("the two card groups", () => {
  it("labels each card with the basis it is measured against", () => {
    // The basis used to ride on a group heading. The row is flat now, so it
    // rides on the card -- the requirement was never "group them", it was
    // "the reader can tell what each figure is measured against".
    // Scoped to the card's basis line, not the whole document: "对成本" also
    // appears inside the unrealised card's hint, and an unscoped query
    // matches both.
    const { container } = view();
    const basisOf = (id: string) =>
      container.querySelector(`[data-card='${id}'] [data-basis]`)!.textContent;
    expect(basisOf("unrealized")).toContain("对成本");
    expect(basisOf("annual")).toContain("对年初市价");
  });

  it("keeps the three existing cards and their wording", () => {
    view();
    expect(screen.getByText("市值")).toBeTruthy();
    expect(screen.getByText("成本")).toBeTruthy();
    expect(screen.getByText("未实现盈亏")).toBeTruthy();
  });

  it("shows no percentage anywhere on the annual card", () => {
    // With no cash account, net contributions are unknowable, so every
    // computable denominator is wrong in a way that reads as right.
    const { container } = view();
    const annualCard = container.querySelector("[data-card='annual']");
    expect(annualCard).toBeTruthy();
    expect(annualCard!.textContent).not.toContain("%");
  });

  it("still shows the percentage on the unrealised card, whose denominator is known", () => {
    // The other branch: dropping percentages everywhere would pass the test
    // above while removing a figure that was never in doubt.
    const { container } = view();
    const unrealized = container.querySelector("[data-card='unrealized']");
    expect(unrealized!.textContent).toContain("%");
  });

  it("gives the year-start total instead of a rate", () => {
    view();
    expect(screen.getByText(/年初总市值/)).toBeTruthy();
  });
});

describe("the taxable card is not on the annual basis", () => {
  it("sits outside the annual card", () => {
    // It answers "how much has been realised for tax", measured from what
    // the shares cost. The two cards beside it measure from the year-start
    // mark. They agreed on every position until the broker's figures landed
    // on EBAY; putting them in one group survived only because of that.
    const { container } = view();
    const annualCard = container.querySelector("[data-card='annual']");
    expect(annualCard!.textContent).not.toContain("应税已实现");
    expect(container.querySelector("[data-card='taxable']")).toBeTruthy();
  });

  it("labels its own basis", () => {
    const { container } = view();
    expect(
      container.querySelector("[data-card='taxable'] [data-basis]")!.textContent,
    ).toContain("对取得成本");
  });

  it("says the excluded sales are missing a cost, not missing a mark", () => {
    // The old wording -- "on a year-start mark rather than an acquisition
    // cost" -- described sales that were IN the total. These are out of it.
    view({ ...ANNUAL, taxable_sales_without_basis: 4 });
    const line = screen.getByTestId("taxable-disclosure");
    expect(line.textContent).toContain("无取得成本记录");
    expect(line.textContent).toContain("未计入");
    expect(line.textContent).toContain("4");
  });
});

describe("the disclosure line, in all four states", () => {
  it("names both counts when both are nonzero", () => {
    view();
    const line = screen.getByTestId("taxable-disclosure");
    expect(line.textContent).toContain("5");
    expect(line.textContent).toContain("4");
    expect(line.className).toMatch(/warn/);
  });

  it("names only the replayed-basis count when nothing is missing", () => {
    view({ ...ANNUAL, taxable_sales_without_basis: 0 });
    const line = screen.getByTestId("taxable-disclosure");
    expect(line.textContent).toContain("年初标记价");
    expect(line.textContent).not.toContain("未计入");
  });

  it("names only the missing count when every basis is an acquisition cost", () => {
    view({ ...ANNUAL, taxable_non_acquisition_basis: 0 });
    const line = screen.getByTestId("taxable-disclosure");
    expect(line.textContent).toContain("未计入");
    expect(line.textContent).not.toContain("年初标记价");
  });

  it("drops the warning entirely once both counts reach zero", () => {
    // This is what next year looks like. A line that stays put once it has
    // nothing to say trains the reader to skip it.
    view({
      ...ANNUAL,
      taxable_non_acquisition_basis: 0,
      taxable_sales_without_basis: 0,
    });
    const line = screen.getByTestId("taxable-disclosure");
    expect(line.className).not.toMatch(/warn/);
    expect(line.textContent).not.toContain("年初标记价");
    expect(line.textContent).not.toContain("未计入");
  });
});

describe("an empty sum is not a zero", () => {
  it("shows a dash when there were no taxable sales at all", () => {
    // $0.00 would state that the year netted to nothing. Nothing was netted.
    view({
      ...ANNUAL,
      taxable_realized: 0,
      taxable_sales_counted: 0,
      taxable_non_acquisition_basis: 0,
      taxable_sales_without_basis: 0,
    });
    // The shared constant, not a literal: the trades table uses the same
    // one, and a local copy is how the two drift into different dashes.
    expect(screen.getByText(NO_VALUE)).toBeTruthy();
    expect(screen.getByTestId("taxable-disclosure").textContent).toContain(
      "没有卖出",
    );
  });

  it("shows $0.00 when sales exist and happen to cancel", () => {
    // The other branch: a real zero, and the count is what separates them.
    const { container } = view({
      ...ANNUAL,
      taxable_realized: 0,
      taxable_sales_counted: 2,
      taxable_non_acquisition_basis: 0,
      taxable_sales_without_basis: 0,
    });
    // The taxable card is its own card, never merged into the annual one.
    const taxableCard = container.querySelector("[data-card='taxable']");
    expect(taxableCard!.textContent).toContain("$0.00");
    expect(screen.getByTestId("taxable-disclosure").textContent).toContain("2 笔");
  });
});

describe("degrading when the annual endpoint refuses", () => {
  it("shows the annual group as unavailable but keeps the other three cards", () => {
    // /annual can refuse (a lot held at the start of the year with no
    // baseline). That must not take down market value, cost and unrealised,
    // which have nothing to do with the year-start mark.
    view(new Error("409"));
    expect(screen.getByText("市值")).toBeTruthy();
    expect(screen.getByText("成本")).toBeTruthy();
    expect(screen.getByText("未实现盈亏")).toBeTruthy();
    expect(screen.getByTestId("annual-unavailable")).toBeTruthy();
  });

  it("does not render a zero in place of the missing figure", () => {
    // A zero would read as "the year was flat", which is a claim. Nothing
    // is known here.
    const { container } = view(new Error("409"));
    const annualCard = container.querySelector("[data-card='annual']");
    expect(annualCard!.textContent).not.toContain("$0.00");
  });
});

describe("the overview page fetches concurrently", () => {
  it("issues the annual request without waiting for the others", async () => {
    // Sequential would pay the cold start and then wait again; concurrent
    // requests queue behind the same cold start and finish together. This
    // repo once shipped the slower shape with a comment defending it.
    //
    // Asserted on the SOURCE rather than by timing: a timing assertion
    // against four mocked promises measures nothing, and the thing that
    // actually matters is that all four sit inside one Promise.all.
    const { readFileSync } = await import("node:fs");
    const path = await import("node:path");
    const src = readFileSync(
      path.join(process.cwd(), "app/page.tsx"),
      "utf-8",
    );
    const call = src.slice(src.indexOf("Promise.all"), src.indexOf("]);"));
    for (const fn of [
      "fetchPortfolioSummary",
      "fetchPositions",
      "fetchAccounts",
      "fetchAnnualPerformance",
    ]) {
      expect(call).toContain(fn);
    }
  });
});


describe("the year's flows, on the annual card", () => {
  it("gives cash and vested as two figures and then their sum", () => {
    const { container } = view();

    const text = annualCard(container).textContent ?? "";
    expect(text).toContain("20,000.00");
    expect(text).toContain("8,000.00");
    expect(text).toContain("12,000.00");
  });

  it("does not call any of it a contribution", () => {
    // annual.py already records why: with no cash account a purchase
    // cannot be told from a redeployed sale, so net contributions are
    // unknowable. A negative net read as "withdrew that much cash" is
    // wrong -- cash went out while vested stock came in -- and that
    // misreading has already happened once, on the day the figure was
    // first computed.
    const { container } = view();

    const text = annualCard(container).textContent ?? "";
    expect(text).not.toContain("投入");
    expect(text).not.toContain("本金");
  });

  it("states the two parts side by side, never as a subset", () => {
    // They DO sum, so it is a real partition -- but they carry opposite
    // signs, and "net −N, of which vested +M" is true arithmetic and false
    // language. Same shape as `OVERSTATED BY -35,418.82`.
    const { container } = view();

    const text = annualCard(container).textContent ?? "";
    expect(text).not.toContain("其中");
    expect(text).not.toContain("分别占");
  });

  it("renders no percent sign anywhere on the card", () => {
    // The standing requirement: this group states no rate of return,
    // because every computable denominator is wrong in a way that reads as
    // right. The residual line reports amounts for the same reason.
    const { container } = view();

    expect(annualCard(container).textContent ?? "").not.toContain("%");
  });
});

describe("the residual line", () => {
  it("names the card it is about, since it sits below the row", () => {
    // A six-card grid is equal-height: a sentence inside one 166px cell
    // stretched all six (180 -> 337 at 1280, and 81px wide by 190px tall at
    // 375, with the row at 691). So it is a strip under the row -- and a
    // strip has to say which figure it is talking about.
    const { container } = view(ANNUAL, withResidual(5460.12));

    expect(container.querySelector("[data-alert]")!.textContent).toContain("今年");
  });

  it("is absent as an ELEMENT when the two routes agree", () => {
    // Queried as an element, not as a missing substring. An assertion that
    // slices text passes when the selector matches nothing at all, which is
    // a test that cannot fail.
    const { container } = view();

    expect(container.querySelector("[data-alert]")).toBeNull();
  });

  it("says the market value outran the ledger when the residual is positive", () => {
    const { container } = view(ANNUAL, withResidual(5460.12));

    const alert = container.querySelector("[data-alert]");
    expect(alert).not.toBeNull();
    expect(alert!.textContent).toContain("5,460.12");
    expect(alert!.textContent).toContain("市值");
  });

  it("says the ledger outran the market value when the residual is negative", () => {
    // The other half of the domain, where a one-sided wording still reads
    // perfectly plausibly.
    const { container } = view(ANNUAL, withResidual(-5460.12));

    const alert = container.querySelector("[data-alert]");
    expect(alert).not.toBeNull();
    expect(alert!.textContent).toContain("账本");
  });

  it("keeps the P&L figure on screen beside the warning", () => {
    // Not a whole-card refusal. A residual says the number is UNCERTAIN; a
    // missing baseline says it cannot be computed at all, and only the
    // second earns replacing the card.
    const { container } = view(ANNUAL, withResidual(5460.12));

    expect(container.querySelector("[data-alert]")).not.toBeNull();
    expect(annualCard(container).textContent).toContain("30,000.00");
  });
});

describe("holdings left out of the reconciliation", () => {
  it("says how many when there are any", () => {
    const { container } = view(
      { ...ANNUAL, reconcile_excluded: 2 },
      { ...SUMMARY, positions_missing_price: 2 },
    );

    expect(annualCard(container).textContent).toContain("2 个持仓缺报价");
  });

  it("says nothing when there are none", () => {
    // The other branch. A disclosure with no condition on it is a sentence
    // that is only true half the time.
    const { container } = view();

    expect(annualCard(container).textContent).not.toContain("缺报价");
  });

  it("reports a disagreement about which lots are priced as its own state", () => {
    const { container } = view(
      { ...ANNUAL, reconcile_excluded: 2 },
      { ...SUMMARY, positions_missing_price: 1 },
    );

    const alert = container.querySelector("[data-alert]");
    expect(alert).not.toBeNull();
    expect(alert!.textContent).toContain("不一致");
  });
});


describe("when the backend has not deployed the new fields yet", () => {
  /** The response as it looks from a frontend that is ahead of the backend. */
  function withoutFlowFields(): AnnualPerformance {
    const partial = { ...ANNUAL } as Record<string, unknown>;
    for (const key of [
      "flow_cash",
      "flow_vested",
      "flow_net",
      "reconcile_start",
      "reconcile_flow",
      "reconcile_ledger",
      "reconcile_excluded",
    ]) {
      delete partial[key];
    }
    // Through unknown: the whole point is that this object is NOT a full
    // AnnualPerformance -- that is the shape a frontend ahead of the backend
    // actually receives, and the cast has to admit it.
    return partial as unknown as AnnualPerformance;
  }

  it("renders no NaN on the card", () => {
    // Vercel and Render deploy off the same push and finish in whatever
    // order they finish. In the window where the frontend is ahead, these
    // KEYS are absent -- and signed(undefined) is "−$NaN", printed straight
    // onto the card. The declared type says `number`, so tsc is silent.
    // reconcile() already guards for exactly this; the flows line did not,
    // which is one rule with two implementations and a guard on only one.
    const { container } = view(withoutFlowFields());

    expect(annualCard(container).textContent).not.toContain("NaN");
  });

  it("still shows the year's P&L, which does not depend on those fields", () => {
    // Degrade the line that cannot be built; keep the figure that can. A
    // blank card would be a bigger regression than the missing hint.
    const { container } = view(withoutFlowFields());

    expect(annualCard(container).textContent).toContain("30,000.00");
    expect(annualCard(container).textContent).toContain("对年初市价");
  });

  it("shows no residual warning either", () => {
    const { container } = view(withoutFlowFields());

    expect(container.querySelector("[data-alert]")).toBeNull();
  });
});

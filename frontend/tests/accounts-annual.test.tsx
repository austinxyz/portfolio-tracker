import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";

import { AccountsTable } from "../app/accounts/AccountsTable";
import type { Account, AnnualPerformance, Position } from "../lib/api";

// globals is false in vitest.config, so testing-library's automatic cleanup
// never registers and the previous test's DOM is still mounted when the next
// one queries.
afterEach(cleanup);

/**
 * This year and realised-for-tax, per account.
 *
 * FOUR P&L COLUMNS, FOUR BASES: 当日 against yesterday's close, 未实现
 * against cost, 今年 against the year-start mark, 报税用已实现 against
 * acquisition cost. The first two name their own basis -- 「当日」 says which
 * day right in the word. 「今年」 DOES NOT: it names a time window, so a
 * reader takes it for the same basis as the 未实现 beside it. Those two
 * differ by $17,100 on EBAY in production, which is why the basis rides on
 * the column header rather than on a footnote below the table.
 *
 * The figures do not come from the accounts endpoint. account-management
 * requires that endpoint to return no market value, cost or P&L, because it
 * must not trigger an external pricing call.
 */

const ACCOUNTS: Account[] = [
  { id: "a1", name: "Chase", tax_type: "taxable", position_count: 1, created_at: "2026-01-01T00:00:00Z" },
  { id: "a2", name: "Roth IRA", tax_type: "tax_free", position_count: 1, created_at: "2026-01-01T00:00:00Z" },
  // Taxable, holds nothing, and truly realised zero for tax. THE
  // load-bearing row: without it an implementation that renders 「—」 for
  // every account passes every other assertion here.
  { id: "a3", name: "新开的账户", tax_type: "taxable", position_count: 0, created_at: "2026-01-01T00:00:00Z" },
];

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAA",
    account: "Chase",
    current_shares: 100,
    avg_cost: 10,
    price: 12,
    price_as_of: "2026-08-26",
    prev_price: 11.9,
    prev_price_as_of: "2026-08-25",
    market_value: 1200,
    cost_basis: 1000,
    unrealized_pnl: 200,
    unrealized_pct: 20,
    day_change: 10,
    bucket: "broad",
    ...over,
  } as Position;
}

const POSITIONS: Position[] = [
  position(),
  position({ ticker: "BBB", account: "Roth IRA", market_value: 500, cost_basis: 400, unrealized_pnl: 100 }),
];

const ANNUAL: AnnualPerformance = {
  realized: 400,
  unrealized: 300,
  total: 700,
  starting_value: 5000,
  sales_without_basis: 0,
  flow_cash: -100,
  flow_vested: 0,
  flow_net: -100,
  reconcile_start: 5000,
  reconcile_flow: -100,
  reconcile_ledger: 700,
  reconcile_excluded: 0,
  taxable_realized: 400,
  taxable_non_acquisition_basis: 0,
  taxable_sales_without_basis: 0,
  taxable_sales_counted: 2,
  by_account: [
    { name: "Chase", total: 450, taxable_realized: 400 },
    { name: "Roth IRA", total: 250, taxable_realized: 0 },
    { name: "新开的账户", total: 0, taxable_realized: 0 },
  ],
  by_bucket: [{ name: "broad", total: 700, taxable_realized: 0 }],
};

function view(annual: AnnualPerformance | Error | null = ANNUAL) {
  return render(
    <AccountsTable accounts={ACCOUNTS} positions={POSITIONS} annual={annual} />,
  );
}

function headerTexts(container: HTMLElement) {
  return [...container.querySelectorAll("th")].map((th) =>
    (th.textContent ?? "").replace(/\s+/g, ""),
  );
}

function cellsOf(container: HTMLElement, account: string) {
  const row = [...container.querySelectorAll("tbody tr")].find((tr) =>
    (tr.textContent ?? "").includes(account),
  )!;
  return [...row.querySelectorAll("td")].map((td) => (td.textContent ?? "").trim());
}

describe("every P&L column names its own basis", () => {
  it("puts the basis in the header, not only in a footnote", () => {
    const { container } = view();
    const heads = headerTexts(container).join(" | ");

    expect(heads).toContain("今年对年初市价");
    expect(heads).toContain("报税用已实现对取得成本");
    // The two that were already there keep theirs.
    expect(heads).toContain("当日对昨收");
    expect(heads).toContain("未实现对成本");
  });

  it("does not put a basis on columns that are not P&L", () => {
    // 市值 / 成本 / 持仓 / 占比 are amounts and counts, not differences,
    // so a basis on them would be noise that dilutes the four that matter.
    const { container } = view();
    const heads = headerTexts(container);

    for (const plain of ["账户", "持仓", "市值", "占比", "成本", "税务类型"]) {
      expect(heads).toContain(plain);
    }
  });
});

describe("the tax column tells 'not applicable' from 'really zero'", () => {
  it("shows an em dash for a tax-free account", () => {
    const { container } = view();

    expect(cellsOf(container, "Roth IRA").at(-1)).toBe("—");
  });

  it("shows $0.00 for a taxable account that realised nothing", () => {
    // The load-bearing case. `$0.00` is a CLAIM -- this account realised
    // zero for tax -- while `—` says the question does not apply. Without
    // this assertion, rendering 「—」 everywhere passes the test above.
    const { container } = view();

    expect(cellsOf(container, "新开的账户").at(-1)).toBe("$0.00");
  });
});

describe("the totals row", () => {
  it("carries the same year figure the annual endpoint reports", () => {
    // The sum guard, landed on screen: per-account figures must add back to
    // the number the overview card shows.
    const { container } = view();
    const totals = [...container.querySelectorAll("tfoot td, tr")]
      .map((el) => el.textContent ?? "")
      .join(" ");

    expect(totals).toContain("$700.00");
  });

  it("reads the endpoint's total rather than summing the rows above it", () => {
    // The fixture is DELIBERATELY inconsistent -- the rows add to 600 while
    // the endpoint says 700 -- because a consistent one cannot tell the two
    // implementations apart. Every other fixture here has rows that sum to
    // the total, so a totals row that summed them would look correct in all
    // of them, and a mutation to summing turned nothing red.
    //
    // Which matters because the discrepancy IS the signal: if a lot never
    // reached a group, a summed total agrees with its own parts and says
    // nothing, while an independent total disagrees visibly.
    const drifted: AnnualPerformance = {
      ...ANNUAL,
      by_account: [
        { name: "Chase", total: 400, taxable_realized: 400 },
        { name: "Roth IRA", total: 200, taxable_realized: 0 },
        { name: "新开的账户", total: 0, taxable_realized: 0 },
      ],
    };

    const { container } = view(drifted);
    const totals = container.querySelector("[data-col='year-total']")?.textContent;

    expect(totals).toContain("700.00");
    expect(totals).not.toContain("600.00");
  });
});

describe("when the response predates the group cuts", () => {
  it("leaves both columns unavailable rather than rendering NaN", () => {
    // Vercel and Render deploy separately. In the window where the frontend
    // is ahead, the response lacks these KEYS -- and `undefined !== null` is
    // true, so a null check passes them into arithmetic and prints NaN while
    // the declared type keeps tsc quiet.
    const partial = { ...ANNUAL } as Record<string, unknown>;
    delete partial.by_account;

    const { container } = view(partial as never);

    // PER CELL. Joining the row and looking for an em dash anywhere is the
    // looseness that let a 0.0% through on the buckets table: a neighbour
    // satisfies it while the cell under test says whatever it likes.
    const row = [...container.querySelectorAll("tbody tr")].find((tr) =>
      (tr.textContent ?? "").includes("Chase"),
    )!;
    const cell = (col: string) =>
      row.querySelector(`[data-col='${col}']`)?.textContent ?? "";

    expect(row.textContent).not.toContain("NaN");
    expect(cell("year")).toBe("—");
    expect(cell("taxable")).toBe("—");
  });

  it("leaves them unavailable when /annual refused outright", () => {
    const { container } = view(new Error("409"));

    expect(cellsOf(container, "Chase").join(" ")).not.toContain("NaN");
  });
});

describe("the disclosure under the table", () => {
  it("says the year columns and the value columns cover different holdings", () => {
    // list_positions defaults to active lots, so 市值 / 成本 / 未实现 see
    // only current holdings while the year columns include lots closed
    // during the year -- 14 of them in production. Adjacent columns invite
    // the reader to subtract one from the other, and these two cannot be.
    const { container } = view();

    const text = container.textContent ?? "";
    expect(text).toContain("已清空");
  });
});


describe("column order, decided for the narrow screen", () => {
  // The table scrolls horizontally, so adding columns does not change the
  // layout -- it changes what is off screen. Measured at 375px with the
  // naive order: 今年 started at 709px and 报税用已实现 at 808px against 373px
  // of visible width, five of ten columns off screen and the two new ones
  // furthest away.
  //
  // These two assertions are what jsdom can reach. Where exactly 今年 lands
  // is a pixel question and belongs to the VISUAL DIFF against the real
  // table, not to a mock whose account column is wide only because it does
  // not truncate.

  const labels = (container: HTMLElement) =>
    [...container.querySelectorAll("th")].map((th) => {
      const basis = th.querySelector("[data-basis]");
      return (basis ? th.textContent!.replace(basis.textContent!, "") : th.textContent)!.trim();
    });

  it("does not leave 今年 as the last column", () => {
    const { container } = view();
    const order = labels(container);

    expect(order.at(-1)).not.toBe("今年");
    expect(order.indexOf("今年")).toBeLessThan(order.indexOf("成本"));
  });

  it("puts 税务类型 next to the column it explains", () => {
    // It is the reason 报税用已实现 shows an em dash on some rows, and a
    // reader checking that has to look at both at once.
    const { container } = view();
    const order = labels(container);

    expect(Math.abs(order.indexOf("税务类型") - order.indexOf("报税用已实现"))).toBe(1);
  });
});

/**
 * The accounts view.
 *
 * The whole point of this page is a distinction the positions table never
 * had to make: an account showing $0.00 because it holds nothing, versus
 * an account showing nothing because none of what it holds could be
 * priced. Both would read as "$0.00" from a naive sum, so the tests below
 * pin the two apart on the criterion that separates them -- how many
 * positions actually contributed to the sum, never the sum itself.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { AccountsTable } from "@/app/accounts/AccountsTable";
import { AccountDetail } from "@/app/accounts/AccountDetail";
import { Distribution } from "@/app/overview/Distribution";
import { groupByAccount } from "@/app/accounts/money";
import type { Account, Position } from "@/lib/api";

// vitest.config sets globals: false, so testing-library never registers
// its own cleanup. Without this the previous test's DOM is still mounted
// and "assert this is absent" finds the last test's copy.
afterEach(cleanup);

function account(over: Partial<Account> = {}): Account {
  return {
    id: "a1",
    name: "Roth IRA",
    tax_type: "tax_free",
    created_at: "2026-01-01T00:00:00",
    position_count: 1,
    ...over,
  };
}

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "NVDA",
    account: "Roth IRA",
    current_shares: 10,
    avg_cost: 100,
    cost_basis: 1000,
    market_value: 1500,
    unrealized_pnl: 500,
    unrealized_pnl_pct: 50,
    status: "active",
    price: 150,
    price_as_of: "2026-08-12",
    price_age_days: 0,
    bucket: null,
    stop: null,
    target1: null,
    target2: null,
    opening_date: null,
    prev_price: 702.29,
    prev_price_as_of: "2026-08-13",
    day_change: 72.4,
    day_change_pct: 2.62,
    ...over,
  };
}

describe("accounts table headers", () => {
  it("renders the ten columns verbatim, in order", () => {
    render(<AccountsTable annual={null} accounts={[account()]} positions={[position()]} />);

    const heads = [...document.querySelectorAll("th")].map((th) => {
      const basis = th.querySelector("[data-basis]");
      return (basis ? th.textContent!.replace(basis.textContent!, "") : th.textContent)!.trim();
    });
    // Labels only: a P&L header now carries its basis in a [data-basis]
    // sub-line, and that sub-line is asserted separately below.
    expect(heads).toEqual([
      "账户",
      "持仓",
      "市值",
      // 今年 sits here rather than last because the table scrolls: at 375px
      // the rightmost columns are simply off screen, and these are the two
      // this round added. Measured, not guessed -- see the VISUAL DIFF.
      "今年",
      // 占比 sits where the buckets table puts it, between 市值 and 成本.
      // The two grouped views share one column order on purpose.
      "占比",
      "成本",
      "当日",
      "未实现",
      // Beside the column it explains: it is the reason 报税用已实现 shows an
      // em dash on some rows.
      "税务类型",
      "报税用已实现",
    ]);
  });

  it("carries 已实现 now that each sale records its cost basis", () => {
    // THIS TEST USED TO ASSERT THE OPPOSITE, and it was right to.
    //
    // Its reason was that rendering a realised column would require each
    // sale's cost basis, "which `trades` does not record" -- and it said so
    // explicitly to stop a later round quietly adding an empty one.
    //
    // `trades.cost_basis_per_share` has existed since migration 0004, and
    // annual_performance computes `taxable_realized` from it. The premise
    // expired; the guard did its job by making this an explicit decision
    // rather than a silent one. The column is neither quiet nor empty, and
    // the assertion is inverted here with the reason attached rather than
    // deleted.
    const { container } = render(
      <AccountsTable annual={null} accounts={[account()]} positions={[position()]} />,
    );
    expect(container.textContent).toContain("报税用已实现");
    // And it states its basis, because 已实现 alone does not say against
    // what -- the annual column beside it is realised too, on a different
    // one, and in production the two differ by $17,100.
    expect(container.textContent).toContain("对取得成本");
  });

  it("aligns every header by what the column IS, not by where it sits", () => {
    // Was two slice() calls over the header list. That is an index rule, and
    // an index rule is what right-aligned a text column's header over
    // left-aligned cells in PositionsTable the moment a column moved -- which
    // is precisely what just happened here: 税务类型 moved from second to
    // ninth. Named columns cannot drift that way.
    render(<AccountsTable annual={null} accounts={[account()]} positions={[position()]} />);

    const LEFT = new Set(["账户", "税务类型"]);
    for (const th of [...document.querySelectorAll("th")]) {
      const basis = th.querySelector("[data-basis]");
      const label = (
        basis ? th.textContent!.replace(basis.textContent!, "") : th.textContent
      )!.trim();
      const want = LEFT.has(label) ? "text-left" : "text-right";
      expect(`${label}:${th.className.includes(want)}`).toBe(`${label}:true`);
    }
  });

  it("aligns each body cell the same way as its own header", () => {
    // The guard this repo wrote down after PositionsTable and never had:
    // headers come from a list while cells are written positionally, so
    // inserting or moving a column can shift one without the other. Compared
    // COLUMN BY COLUMN rather than asserting each side against its own
    // expected list, which is how two lists drift while both stay green.
    render(<AccountsTable annual={null} accounts={[account()]} positions={[position()]} />);

    const heads = [...document.querySelectorAll("th")];
    const cells = [...document.querySelectorAll("tbody tr")][0].querySelectorAll("td");
    expect(cells.length).toBe(heads.length);

    for (let i = 0; i < heads.length; i += 1) {
      const side = heads[i].className.includes("text-right") ? "right" : "left";
      const cellSide = cells[i].className.includes("text-right") ? "right" : "left";
      expect(`col${i}:${cellSide}`).toBe(`col${i}:${side}`);
    }
  });

  it("keeps the backend's name ordering rather than re-sorting", () => {
    // list_accounts already orders by name. Two sorts drift apart, and
    // the frontend has no ordering knowledge the backend lacks.
    render(
      <AccountsTable annual={null}
        accounts={[
          account({ id: "a2", name: "Zeta", position_count: 0 }),
          account({ id: "a1", name: "Alpha", position_count: 0 }),
        ]}
        positions={[]}
      />,
    );
    const names = [...document.querySelectorAll("[data-account-name]")].map(
      (el) => el.textContent,
    );
    expect(names).toEqual(["Zeta", "Alpha"]);
  });

  it("renders one row per account, including one with nothing in it", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account(), account({ id: "a2", name: "新开的账户", position_count: 0 })]}
        positions={[position()]}
      />,
    );
    // Two accounts plus the totals row the buckets table has always had.
    expect(document.querySelectorAll("tbody tr")).toHaveLength(3);
    expect(screen.getByText("新开的账户")).toBeInTheDocument();
  });
});

/**
 * The three shapes an account's money can take.
 *
 * `[].reduce((s, x) => s + x, 0)` returns 0, and so does summing three
 * positions that all had `market_value: null`. The two are numerically
 * identical and semantically opposite, so nothing downstream can tell
 * them apart from the total alone. Every assertion here is written on
 * the rendered distinction, and the implementation must decide on the
 * count of contributors -- 4.6 probes exactly that.
 */
describe("零 / 缺价 / 部分缺价", () => {
  const row = (name: string) =>
    document.querySelector(`[data-account-row="${name}"]`) as HTMLElement;
  const cell = (name: string, col: string) =>
    row(name).querySelector(`[data-col="${col}"]`)!.textContent;

  it("an account holding nothing is really zero, and says so", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "新开的账户", tax_type: "taxable", position_count: 0 })]}
        positions={[]}
      />,
    );

    expect(cell("新开的账户", "count")).toBe("0");
    expect(cell("新开的账户", "value")).toBe("$0.00");
    expect(cell("新开的账户", "basis")).toBe("$0.00");
    expect(cell("新开的账户", "unrealized")).toBe("$0.00");
    // 0/0 is not 0% -- there is no cost to have gained nothing against.
    expect(cell("新开的账户", "pct")).toBe("—");
    expect(row("新开的账户").textContent).not.toContain("缺报价");
  });

  it("an account whose positions are all unquoted cannot be added up at all", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Chase", position_count: 3 })]}
        positions={[
          position({ ticker: "A", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 1000 }),
          position({ ticker: "B", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 2000 }),
          position({ ticker: "C", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 3000 }),
        ]}
      />,
    );

    // The count is a fact we have; none of the money is.
    expect(cell("Chase", "count")).toBe("3");
    expect(cell("Chase", "value")).toBe("—");
    expect(cell("Chase", "basis")).toBe("—");
    expect(cell("Chase", "unrealized")).toBe("—");
    expect(cell("Chase", "pct")).toBe("—");
    expect(cell("Chase", "missing")).toContain("3 个缺报价");
  });

  it("an account with some quotes shows the priced subtotal and flags the rest", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Chase", position_count: 2 })]}
        positions={[
          position({
            ticker: "A",
            account: "Chase",
            market_value: 1500,
            cost_basis: 1000,
            unrealized_pnl: 500,
          }),
          position({
            ticker: "B",
            account: "Chase",
            market_value: null,
            unrealized_pnl: null,
            cost_basis: 9999,
          }),
        ]}
      />,
    );

    // 9999 is deliberately large: an implementation that sums cost_basis
    // over every position rather than over the priced ones renders
    // $10,999.00 here, and the resulting 未实现 goes negative.
    expect(cell("Chase", "value")).toBe("$1,500.00");
    expect(cell("Chase", "basis")).toBe("$1,000.00");
    expect(cell("Chase", "unrealized")).toBe("+$500.00");
    expect(cell("Chase", "pct")).toBe("+50.0%");
    expect(cell("Chase", "missing")).toContain("1 个缺报价");
  });

  it("an account whose positions are priced at a true zero still shows $0.00", () => {
    // The case that makes "is the total 0?" an unusable criterion: this
    // account IS worth zero, and must not be rendered as unknowable.
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Chase", position_count: 1 })]}
        positions={[
          position({
            account: "Chase",
            market_value: 0,
            cost_basis: 0,
            unrealized_pnl: 0,
          }),
        ]}
      />,
    );

    expect(cell("Chase", "value")).toBe("$0.00");
    expect(cell("Chase", "pct")).toBe("—");
    expect(row("Chase").textContent).not.toContain("缺报价");
  });
});

/**
 * The overview's per-account bars and this page answer the same question
 * about the same data. They were computed by two separate reductions until
 * this change; the test below is what keeps them from drifting.
 */
describe("总览与账户页共用同一个分组函数", () => {
  const mixed = [
    position({ ticker: "NVDA", account: "Roth IRA", market_value: 30000, cost_basis: 20000, unrealized_pnl: 10000 }),
    position({ ticker: "AAPL", account: "Chase", market_value: 60000, cost_basis: 50000, unrealized_pnl: 10000 }),
    // The unquoted one is the interesting case: it must be counted in the
    // row and excluded from the money on both surfaces, identically.
    position({ ticker: "KWEB", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 5000 }),
  ];

  it("renders the same market value on both surfaces for the same positions", () => {
    render(
      <AccountsTable annual={null}
        accounts={[
          account({ id: "a1", name: "Chase", position_count: 2 }),
          account({ id: "a2", name: "Roth IRA", position_count: 1 }),
        ]}
        positions={mixed}
      />,
    );
    const fromTable = document
      .querySelector('[data-account-row="Chase"] [data-col="value"]')!
      .textContent;

    cleanup();

    render(<Distribution positions={mixed} mode="account" />);
    const fromBars = document
      .querySelector('[data-testid="row-Chase"] .font-mono')!
      .textContent;

    expect(fromTable).toBe(fromBars);
    expect(fromTable).toBe("$60,000.00");
  });

  it("both read their number from groupByAccount, not from their own reduce", () => {
    // Named so the coupling is visible: if either surface stops calling
    // this, the equality above still holds by coincidence until someone
    // edits one of the two reductions.
    const grouped = groupByAccount(mixed);
    expect(grouped.get("Chase")!.value).toBe(60000);
    expect(grouped.get("Chase")!.count).toBe(2);
    expect(grouped.get("Chase")!.missing).toBe(1);
  });
});

/**
 * tax_type is the one field GET /api/accounts supplies that the positions
 * endpoint cannot, and this is the first surface in the app to show it.
 * The raw value stays visible next to the label: the label is a
 * convenience, the stored value is what MCP callers see.
 */
describe("tax_type pill", () => {
  const pillOf = (name: string) =>
    document.querySelector(`[data-account-row="${name}"] [data-tax-pill]`)!;

  it("shows the Chinese label and the stored value together", () => {
    render(
      <AccountsTable annual={null}
        accounts={[
          account({ id: "a1", name: "Roth", tax_type: "tax_free" }),
          account({ id: "a2", name: "Brokerage", tax_type: "taxable" }),
          account({ id: "a3", name: "401k", tax_type: "tax_deferred" }),
        ]}
        positions={[]}
      />,
    );

    expect(pillOf("Roth").textContent).toBe("免税tax_free");
    expect(pillOf("Brokerage").textContent).toBe("应税taxable");
    expect(pillOf("401k").textContent).toBe("递延tax_deferred");
  });

  it("falls back to the raw value alone when the backend adds a fourth kind", () => {
    // Rendering "undefined" beside an unrecognised value would look like
    // a bug in the account rather than a label this build has not learned.
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Roth", tax_type: "trust" })]}
        positions={[]}
      />,
    );
    expect(pillOf("Roth").textContent).toBe("trust");
  });
});

/**
 * The detail panel beside the accounts table.
 *
 * Three stats, not four: the count is a count and sits in the title row,
 * because putting it in the same four-up grid as three money figures makes
 * it read as a fourth money figure. There is no 已实现 stat for the same
 * reason the table has no 已实现 column.
 */
describe("账户详情面板", () => {
  const roth = account({ name: "Roth IRA", tax_type: "tax_free", position_count: 2 });
  const held = [
    position({ ticker: "NVDA", account: "Roth IRA", market_value: 30000, cost_basis: 20000, unrealized_pnl: 10000 }),
    position({ ticker: "AVGO", account: "Roth IRA", market_value: 10000, cost_basis: 10000, unrealized_pnl: 0 }),
  ];

  it("shows exactly three stats and none of them is 已实现", () => {
    render(<AccountDetail account={roth} positions={held} />);

    const labels = [...document.querySelectorAll("[data-stat]")].map(
      (el) => el.querySelector("[data-stat-label]")!.textContent,
    );
    expect(labels).toEqual(["市值", "成本", "未实现"]);
  });

  it("puts the position count in the title row, not among the stats", () => {
    render(<AccountDetail account={roth} positions={held} />);

    expect(document.querySelector("[data-detail-head]")!.textContent).toContain(
      "· 2 个持仓",
    );
  });

  it("lists the positions held in that account", () => {
    render(<AccountDetail account={roth} positions={held} />);

    const rows = [...document.querySelectorAll("[data-holding]")].map(
      (el) => el.getAttribute("data-holding"),
    );
    expect(rows).toEqual(["NVDA", "AVGO"]);
  });

  it("gives an empty account a sentence rather than an empty box", () => {
    render(
      <AccountDetail
        account={account({ name: "新开的账户", tax_type: "taxable", position_count: 0 })}
        positions={[]}
      />,
    );

    expect(screen.getByText("这个账户还没有持仓")).toBeInTheDocument();
    expect(
      screen.getByText(/经 Claude skill 用 record_trade 记下第一笔交易后，这里会出现。/),
    ).toBeInTheDocument();
    // The stats are still there, showing a real zero.
    expect(document.querySelectorAll("[data-stat]")).toHaveLength(3);
  });

  it("states what the app does with tax_type and stops there", () => {
    render(<AccountDetail account={roth} positions={held} />);

    const note = document.querySelector("[data-tax-note]")!.textContent!;
    expect(note).toBe(
      "该字段在建账户时固定，之后不可修改。本应用不根据它做任何计算或分类。",
    );
  });

  it("carries no tax advice vocabulary anywhere on the panel", () => {
    // The design source's note discussed filing and holding periods. This
    // app has no tax logic to support any of it, and a sentence about
    // filing reads as advice regardless of intent. Asserted across the
    // whole panel, not just the note, so it cannot reappear elsewhere.
    const { container } = render(<AccountDetail account={roth} positions={held} />);

    for (const word of ["报税", "申报", "税负", "长期", "短期", "建议"]) {
      expect(container.textContent).not.toContain(word);
    }
  });

  it("cannot be added up when the account's positions are all unquoted", () => {
    const { container } = render(
      <AccountDetail
        account={account({ name: "Chase", position_count: 2 })}
        positions={[
          position({ ticker: "A", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 1000 }),
          position({ ticker: "B", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 2000 }),
        ]}
      />,
    );

    const values = [...document.querySelectorAll("[data-stat] [data-stat-value]")].map(
      (el) => el.textContent,
    );
    expect(values).toEqual(["—", "—", "—"]);
    expect(container.textContent).toContain("2 个缺报价");
  });
});

/**
 * The wiring between the table and the panel.
 *
 * The subtitle promises "点账户看它下面的持仓", and the panel opens off
 * `?account=`. Both halves were tested above in isolation; this is the
 * link between them, which is exactly the seam that shipped a bug on the
 * positions page last round.
 */
describe("选中账户的接线", () => {
  it("links each account name to its own detail URL", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Roth IRA" })]}
        positions={[position()]}
      />,
    );
    const link = document.querySelector('[data-account-row="Roth IRA"] a')!;
    expect(link.getAttribute("href")).toBe("/accounts?account=Roth+IRA");
  });

  it("marks only the selected row", () => {
    render(
      <AccountsTable annual={null}
        accounts={[
          account({ id: "a1", name: "Roth IRA" }),
          account({ id: "a2", name: "Chase" }),
        ]}
        positions={[]}
        selected="Chase"
      />,
    );
    expect(document.querySelector('[data-account-row="Chase"]')!.className).toContain(
      "bg-sel",
    );
    expect(
      document.querySelector('[data-account-row="Roth IRA"]')!.className,
    ).not.toContain("bg-sel");
  });

  it("marks nothing when the URL names an account that does not exist", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account({ name: "Roth IRA" })]}
        positions={[]}
        selected="没有这个账户"
      />,
    );
    expect(document.querySelectorAll(".bg-sel")).toHaveLength(0);
  });
});

/**
 * The missing-quote banner says two different things.
 *
 * "the amounts above understate the account" is only true when there are
 * amounts above. With every position unquoted there is nothing to
 * understate, and the sentence describes a number the panel is not
 * showing. Found in a browser, not by the earlier tests -- those asserted
 * the count appeared and stopped there.
 */
describe("缺报价横幅的两种措辞", () => {
  const banner = () => document.querySelector("[data-missing-note]")!.textContent!;

  it("calls a partial gap an understatement, because it is one", () => {
    render(
      <AccountDetail
        account={account({ name: "Chase", position_count: 2 })}
        positions={[
          position({ ticker: "A", account: "Chase", market_value: 1500, cost_basis: 1000, unrealized_pnl: 500 }),
          position({ ticker: "B", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 900 }),
        ]}
      />,
    );
    expect(banner()).toContain("1 个缺报价");
    expect(banner()).toContain("低估");
  });

  it("does not claim an understatement when there is no number to understate", () => {
    render(
      <AccountDetail
        account={account({ name: "Chase", position_count: 2 })}
        positions={[
          position({ ticker: "A", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 1000 }),
          position({ ticker: "B", account: "Chase", market_value: null, unrealized_pnl: null, cost_basis: 900 }),
        ]}
      />,
    );
    expect(banner()).toContain("2 个缺报价");
    expect(banner()).not.toContain("低估");
    expect(banner()).toContain("加不出来");
  });
});

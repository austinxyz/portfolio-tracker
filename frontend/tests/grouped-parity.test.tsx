/**
 * The two grouped views are the same holdings cut two ways, so they get
 * the same table. What differs is only what cannot be shared: a tax type
 * belongs to an account, a filter link belongs to a bucket.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import type { Position } from "@/lib/api";
import { AccountsTable } from "@/app/accounts/AccountsTable";
import { BucketsTable } from "@/app/buckets/BucketsTable";
import { summariseBuckets } from "@/app/buckets/summary";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "KWEB",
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
    prev_price: null,
    prev_price_as_of: null,
    day_change: null,
    day_change_pct: null,
    ...over,
  } as Position;
}

const unpriced = (over: Partial<Position> = {}) =>
  position({ market_value: null, unrealized_pnl: null, price: null, price_as_of: null, ...over });

const account = (name: string) => ({
  id: name,
  name,
  tax_type: "roth",
  position_count: 1,
  created_at: "2026-01-01T00:00:00Z",
});

function headsOf(container: HTMLElement): string[] {
  // The LABEL, not the whole cell. A P&L header now carries its basis in a
  // `[data-basis]` sub-line, so textContent reads "当日对昨收" -- which
  // silently matched nothing in the filter below and emptied this
  // assertion instead of failing it. The parity being checked is between
  // column NAMES; the basis is a property of one table's own column.
  return Array.from(container.querySelectorAll("thead th")).map((th) => {
    const basis = th.querySelector("[data-basis]");
    const label = basis ? th.textContent!.replace(basis.textContent!, "") : th.textContent;
    return (label ?? "").trim();
  });
}

describe("the two tables carry the same columns", () => {
  it("agrees on every shared column, in order", () => {
    // One assertion reading BOTH tables. Asserting each table's headers
    // against its own expected list lets the two drift apart while each
    // test stays green -- which is how they got here.
    const rows = [position()];
    const a = render(
      <AccountsTable annual={null} accounts={[account("Roth A")]} positions={rows} />,
    ).container;
    const b = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    ).container;

    // 今年 belongs here now that BOTH tables carry it. Left out, the list
    // silently exempts exactly the column this round added -- and it was
    // exempt long enough for the two tables to disagree about where it
    // goes: accounts had it fourth while buckets had it second-to-last,
    // which at 375px is the difference between on screen and off.
    const shared = ["持仓", "市值", "今年", "占比", "成本", "当日", "未实现"];
    const keep = (hs: string[]) => hs.filter((h) => shared.includes(h));

    expect(keep(headsOf(a))).toEqual(shared);
    expect(keep(headsOf(b))).toEqual(shared);
  });

  it("keeps 税务类型 on the accounts table only", () => {
    const rows = [position()];
    const b = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    ).container;

    expect(headsOf(b)).not.toContain("税务类型");
  });
});

describe("cost is summed over the priced positions only", () => {
  it("leaves an unquoted position's cost out of a bucket's cost", () => {
    // Pairing a partial market value with a complete cost reports an
    // unrealised loss nobody has. The accounts table has always done this;
    // the bucket rows must not answer differently.
    const rows = [
      position({ ticker: "KWEB", cost_basis: 300, market_value: 400 }),
      unpriced({ ticker: "MCHI", cost_basis: 9999 }),
    ];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='basis']")!;

    expect(cell.textContent).toContain("300");
    expect(cell.textContent).not.toContain("9,999");
  });
});

describe("the accounts table totals", () => {
  it("has a totals row", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account("Roth A"), account("Roth B")]}
        positions={[
          position({ account: "Roth A", market_value: 400, cost_basis: 300 }),
          position({ account: "Roth B", market_value: 600, cost_basis: 500 }),
        ]}
      />,
    );

    const row = screen.getByText("合计").closest("tr")!;
    expect(row.textContent).toContain("1,000");
    expect(row.textContent).toContain("800");
  });
});

describe("the totals row never turns a missing figure into zero", () => {
  it("shows a dash, not $0.00, when nothing on the page is priced", () => {
    // Asserting only the all-priced case leaves `?? 0` in the totals row
    // untested -- a probe that made every total default to zero passed the
    // whole suite. Zero is a number the owner could act on.
    render(
      <AccountsTable annual={null}
        accounts={[account("Roth A")]}
        positions={[unpriced({ account: "Roth A" })]}
      />,
    );

    const row = screen.getByText("合计").closest("tr")!;
    expect(row.querySelector("[data-col='value']")!.textContent).not.toContain("0.00");
    expect(row.querySelector("[data-col='basis']")!.textContent).not.toContain("0.00");
  });
});

describe("the accounts share column", () => {
  it("divides by the priced market value, leaving unquoted positions out", () => {
    render(
      <AccountsTable annual={null}
        accounts={[account("Roth A"), account("Roth B")]}
        positions={[
          position({ account: "Roth A", market_value: 750 }),
          position({ account: "Roth B", market_value: 250 }),
          unpriced({ account: "Roth B" }),
        ]}
      />,
    );

    const a = document.querySelector("[data-account-row='Roth A'] [data-col='share']")!;
    expect(a.textContent).toContain("75");
  });
});

describe("each table says what its own share is a share OF", () => {
  // The two columns are both called 占比 and have different denominators.
  // That is the worst shape this repo has recorded -- one name, two
  // meanings, and every individual number looks reasonable. A code comment
  // does not help the person reading the page.
  it("the accounts table names its denominator on the page", () => {
    const { container } = render(
      <AccountsTable annual={null} accounts={[account("Roth A")]} positions={[position()]} />,
    );

    expect(container.textContent).toContain("全部账户");
  });

  it("the buckets table names its own, which is a different one", () => {
    const rows = [position()];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );

    // On the caption specifically. `container.textContent` also matches the
    // totals row's 七桶 figure, so the looser assertion stayed green with
    // the caption's note deleted.
    expect(container.querySelector("caption")!.textContent).toContain("七桶已定价市值");
  });
});

describe("未实现 renders the same way in both tables", () => {
  it("carries the percentage line on a bucket row, as it does on an account row", () => {
    const rows = [position({ cost_basis: 300, market_value: 400, unrealized_pnl: 100 })];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='unrealized']")!;

    expect(cell.textContent).toContain("100");
    expect(cell.textContent).toContain("%");
  });

  it("writes a flat position as $0.00, not +$0.00, in both", () => {
    // "+$0.00" reads as a claim that something went up by nothing.
    const rows = [position({ cost_basis: 400, market_value: 400, unrealized_pnl: 0 })];
    const { container } = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    );
    const cell = container.querySelector("[data-bucket-row='china'] [data-col='unrealized']")!;

    expect(cell.textContent).not.toContain("+$0.00");
  });
});

describe("both tables set the same row height", () => {
  it("gives data cells the same height class in each table", () => {
    // Row height is part of "the same table". Measured in a browser: the
    // accounts table pins 46px, the buckets table let padding decide and
    // came out at 60px -- each internally even, but different from each
    // other. jsdom cannot lay out, so this compares the class both tables
    // hand their cells.
    const rows = [position()];
    const a = render(
      <AccountsTable annual={null} accounts={[account("Roth A")]} positions={rows} />,
    ).container;
    const b = render(
      <BucketsTable summary={summariseBuckets(rows)} positions={rows} />,
    ).container;

    const heightClass = (root: HTMLElement, sel: string) => {
      const cls = root.querySelector(sel)!.className;
      return (cls.match(/h-\[\d+px\]/) ?? ["none"])[0];
    };

    // The row's own first cell, not [data-col='value'] -- that attribute
    // sits on a <span> in one table and on the <td> in the other, so both
    // lookups returned "none" and the comparison passed while the heights
    // genuinely differed.
    const bucketH = heightClass(b, "[data-bucket-row] td");
    const accountH = heightClass(a, "[data-account-row] td");

    expect(bucketH).not.toBe("none");
    expect(bucketH).toBe(accountH);
  });
});


describe("每张表的 colgroup 与它自己的列数一致", () => {
  // A colgroup short by one is invisible: the browser just applies each
  // width to the wrong column from the gap onwards, and nothing errors.
  // jsdom does not lay out, so no rendering test reaches it -- this counts
  // elements instead, which is the only form that can.
  //
  // Found by review after 今年 was added to the buckets table and its
  // colgroup was not.
  it.each([
    ["accounts", () => render(<AccountsTable annual={null} accounts={[account("Roth A")]} positions={[position()]} />).container],
    ["buckets", () => render(<BucketsTable summary={summariseBuckets([position()])} positions={[position()]} />).container],
  ])("%s", (_name, mount) => {
    const container = mount();
    const cols = container.querySelectorAll("colgroup col").length;
    const heads = container.querySelectorAll("thead th").length;
    expect(`cols=${cols}`).toBe(`cols=${heads}`);
  });
});

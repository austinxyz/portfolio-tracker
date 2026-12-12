/**
 * What the trades page actually puts on screen, and in what order it gets
 * there.
 *
 * The order is the whole point: the backend has already filtered by
 * direction / account / dates / ticker, then the bucket predicate runs
 * here, and only then is the result sliced. Slice anywhere earlier and the
 * page length starts depending on the bucket condition — 50 rows asked for,
 * 12 delivered, a total that describes neither.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Position, Trade } from "@/lib/api";
import { bucketMap } from "@/app/trades/buckets";
import { visibleRows } from "@/app/trades/rows";
import type { TradeQuery } from "@/app/trades/query";
import { Pager } from "@/app/trades/Pager";

afterEach(cleanup);

function position(ticker: string, bucket: string | null): Position {
  return {
    ticker, account: "Chase", current_shares: 1, avg_cost: 1, cost_basis: 1,
    market_value: 1, unrealized_pnl: 0, unrealized_pnl_pct: 0, status: "active",
    price: 1, price_as_of: "2026-08-11", price_age_days: 0, bucket,
    stop: null, target1: null, target2: null, opening_date: null,
    prev_price: 1, prev_price_as_of: "2026-08-10", day_change: 0, day_change_pct: 0,
  };
}

function ledger(count: number, ticker = "AAPL"): Trade[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `${ticker}-${i}`, ticker, account: "Chase", action: "buy",
    shares: 1, price: 1, fees: 0, trade_date: "2026-01-05",
    note: null, created_at: "2026-01-05T00:00:00Z",
    gross_amount: 1, net_amount: 1,
    cost_basis_per_share: null, realized_pnl: null,
  })) as Trade[];
}

const MAP = bucketMap([position("AAPL", "blue_chip"), position("VTI", "broad")]);

describe("the first page of an unfiltered ledger", () => {
  it("shows the default page size and says which rows they are", () => {
    // Both halves asserted together. A page that renders 50 rows and says
    // nothing leaves the reader unable to tell 50-of-128 from 50-of-50.
    const view = visibleRows(ledger(128), MAP, { page: 1, per: 50 });

    expect(view.rows).toHaveLength(50);
    expect(view.total).toBe(128);
    expect(view.pages).toBe(3);
    expect(view.label).toBe("第 1–50 笔，共 128 笔");
  });

  it("counts the last page as the remainder, not a full one", () => {
    const view = visibleRows(ledger(128), MAP, { page: 3, per: 50 });

    expect(view.rows).toHaveLength(28);
    expect(view.label).toBe("第 101–128 笔，共 128 笔");
  });
});

describe("a bucket condition changes the total and the page count, never the page size", () => {
  it("still fills the first page, and leaves the remainder for the second", () => {
    // THE case that separates slicing-last from slicing-first. With the
    // slice first, page one would hand 50 rows to the bucket filter and
    // render whatever survived — a page of 30, then a page of 30, and a
    // total nobody can act on.
    const trades = [...ledger(60, "AAPL"), ...ledger(68, "VTI")];

    const first = visibleRows(trades, MAP, { page: 1, per: 50, bucket: "blue_chip" });
    expect(first.rows).toHaveLength(50);
    expect(first.total).toBe(60);
    expect(first.pages).toBe(2);

    const second = visibleRows(trades, MAP, { page: 2, per: 50, bucket: "blue_chip" });
    expect(second.rows).toHaveLength(10);
    expect(second.rows.every((t) => t.ticker === "AAPL")).toBe(true);
  });
});

describe("a page past the end", () => {
  it("comes back to the first page and says so", () => {
    // Out-of-range needs the row count, so it cannot be settled where the
    // URL is read. An empty table here would read as "nothing matched".
    const view = visibleRows(ledger(128), MAP, { page: 99, per: 50 });

    expect(view.page).toBe(1);
    expect(view.rows).toHaveLength(50);
    expect(view.problem).toContain("第 99 页不存在");
  });

  it("says nothing when the page exists", () => {
    const view = visibleRows(ledger(128), MAP, { page: 2, per: 50 });

    expect(view.page).toBe(2);
    expect(view.problem).toBeNull();
  });

  it("treats an empty result as one page, not as out of range", () => {
    // Zero rows is a legitimate answer to a filter. Reporting "page 1 does
    // not exist" over it would turn an empty filter into an error.
    const view = visibleRows([], MAP, { page: 1, per: 50 });

    expect(view.pages).toBe(1);
    expect(view.problem).toBeNull();
    expect(view.label).toBe("0 笔");
  });
});

describe("the pager", () => {
  it("writes the range and the three sizes, verbatim", () => {
    render(<Pager view={visibleRows(ledger(128), MAP, { page: 2, per: 50 })} query={{ page: 2, per: 50 } as TradeQuery} />);

    expect(screen.getByTestId("page-range")).toHaveTextContent("第 51–100 笔，共 128 笔");
    expect(screen.getAllByTestId(/^per-/).map((b) => b.textContent)).toEqual([
      "50",
      "100",
      "200",
    ]);
  });

  it("offers no 'everything' size", () => {
    render(<Pager view={visibleRows(ledger(128), MAP, { page: 1, per: 50 })} query={{ page: 1, per: 50 } as TradeQuery} />);

    expect(screen.queryByText("全部")).toBeNull();
  });

  it("disables the step that would leave the range", () => {
    // Rendered but inert, not hidden: a control that disappears moves every
    // other control sideways between pages.
    render(<Pager view={visibleRows(ledger(128), MAP, { page: 1, per: 50 })} query={{ page: 1, per: 50 } as TradeQuery} />);

    expect(screen.getByTestId("page-prev").tagName).toBe("SPAN");
    expect(screen.getByTestId("page-next").tagName).toBe("A");
  });

  it("marks the current page", () => {
    render(<Pager view={visibleRows(ledger(128), MAP, { page: 2, per: 50 })} query={{ page: 2, per: 50 } as TradeQuery} />);

    const current = screen.getAllByTestId(/^page-n-/).filter(
      (n) => n.getAttribute("aria-current") === "page",
    );
    expect(current.map((n) => n.textContent)).toEqual(["2"]);
  });
});

describe("the page renders what visibleRows decided", () => {
  const source = () =>
    readFileSync(path.join(process.cwd(), "app/trades/page.tsx"), "utf-8");

  it("passes the sliced rows to the table, not the whole ledger", () => {
    const src = source();

    expect(src).toContain("visibleRows(");
    expect(src).toMatch(/trades=\{view\.rows\}/);
  });

  it("no longer claims there is no pagination", () => {
    expect(source()).not.toContain("There is no pagination");
  });
});

describe("a ledger long enough to matter does not grow an endless row of numbers", () => {
  // At the threshold this spec itself names -- 2000 rows -- fifty to a page
  // is FORTY page buttons. Rendering all of them is fine at three pages and
  // overflows a phone at forty, and no fixture in this file would have
  // noticed: the local ledger has eleven rows.
  const many = () => visibleRows(ledger(2000), MAP, { page: 20, per: 50 });

  it("shows a window around the current page, not every page", () => {
    render(<Pager view={many()} query={{ page: 20, per: 50 } as TradeQuery} />);

    const numbers = screen.getAllByTestId(/^page-n-/);
    expect(numbers.length).toBeLessThanOrEqual(9);
  });

  it("keeps the first and last page one click away", () => {
    // A window that only walks by one turns "go to the end" into a
    // thirty-nine click journey.
    render(<Pager view={many()} query={{ page: 20, per: 50 } as TradeQuery} />);

    const labels = screen.getAllByTestId(/^page-n-/).map((n) => n.textContent);
    expect(labels[0]).toBe("1");
    expect(labels[labels.length - 1]).toBe("40");
    expect(labels).toContain("20");
  });

  it("says where the gaps are", () => {
    render(<Pager view={many()} query={{ page: 20, per: 50 } as TradeQuery} />);

    expect(screen.getAllByTestId("page-gap").length).toBeGreaterThan(0);
  });

  it("still lists every page when they all fit", () => {
    // The other branch: windowing a three-page ledger would hide nothing and
    // cost a reader the direct click.
    render(<Pager view={visibleRows(ledger(128), MAP, { page: 1, per: 50 })} query={{ page: 1, per: 50 } as TradeQuery} />);

    expect(screen.getAllByTestId(/^page-n-/).map((n) => n.textContent)).toEqual(["1", "2", "3"]);
    expect(screen.queryAllByTestId("page-gap")).toHaveLength(0);
  });
});

describe("paging costs no client boundary", () => {
  it("leaves the repo with exactly one, the error page", () => {
    // Unreachable from a rendering test: a component that opts into the
    // client renders perfectly well. Only reading the files can see it, and
    // a pager is the classic place to reach for useState.
    const walk = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
        e.isDirectory()
          ? walk(path.join(dir, e.name))
          : /\.tsx?$/.test(e.name)
            ? [path.join(dir, e.name)]
            : [],
      );

    const client = walk(path.join(process.cwd(), "app"))
      .filter((f) => /^\s*["']use client["']/m.test(readFileSync(f, "utf-8")))
      .map((f) => path.relative(process.cwd(), f).split(path.sep).join("/"));

    expect(client).toEqual(["app/error.tsx"]);
  });
});

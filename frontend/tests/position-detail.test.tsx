/**
 * The detail panel.
 *
 * Three things here are absences, and each is a visible difference from the
 * design source: no realised stat, no tab bar, no company name. The tab bar
 * goes because only one tab survives — a tab strip with a single tab is
 * chrome that explains nothing.
 *
 * The baseline-date row is the subtle one. It is labelled 基线日 rather than
 * the design's 建仓于 because data-import defines opening_date as a day-0
 * baseline, not a first purchase; most real lots have none, and calling
 * 2026-01-01 an entry date would be a plausible-looking lie.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import type { Position, Trade } from "@/lib/api";
import { PositionDetail } from "@/app/positions/PositionDetail";
import {
  closeHref,
  readQuery,
  selectHref,
  selectPosition,
} from "@/app/positions/query";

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

function trade(over: Partial<Trade> = {}): Trade {
  return {
    // The realised fields are null here on purpose. This panel lists a
    // position's trades and says nothing about realised P&L; supplying
    // values would imply it does.
    cost_basis_per_share: null,
    realized_pnl: null,
    id: "t1",
    ticker: "NVDA",
    account: "Roth IRA",
    action: "buy",
    shares: 25,
    price: 388,
    fees: 0,
    trade_date: "2024-03-12",
    note: null,
    created_at: "2024-03-12T00:00:00",
    gross_amount: 9700,
    net_amount: 9700,
    ...over,
  };
}

const ALL = [
  position(),
  position({ ticker: "AVGO", account: "Roth IRA" }),
  position({ ticker: "NVDA", account: "Chase" }),
];

describe("selecting by (ticker, account)", () => {
  it("finds the position named in the URL", () => {
    expect(selectPosition(ALL, "NVDA", "Chase")?.account).toBe("Chase");
  });

  it("keeps the two NVDAs apart, because a ticker is not an identity here", () => {
    // The API never hands out lot UUIDs; (ticker, account) is the identity.
    expect(selectPosition(ALL, "NVDA", "Roth IRA")?.account).toBe("Roth IRA");
  });

  it("returns nothing when the pair does not exist, rather than throwing", () => {
    // These are external inputs. A mistyped link should collapse the panel,
    // not turn the whole page into an error.
    expect(selectPosition(ALL, "NVDA", "Nonexistent")).toBeNull();
    expect(selectPosition(ALL, "NOSUCH", "Roth IRA")).toBeNull();
  });

  it("returns nothing when only one half is supplied", () => {
    expect(selectPosition(ALL, "NVDA", undefined)).toBeNull();
    expect(selectPosition(ALL, undefined, "Roth IRA")).toBeNull();
  });
});

describe("the stats", () => {
  it("shows three, not the design's four", () => {
    const { container } = render(<PositionDetail position={position()} trades={[]} />);
    expect(container.querySelectorAll("[data-stat]")).toHaveLength(3);
  });

  it("labels them 市值 / 成本 / 未实现", () => {
    render(<PositionDetail position={position()} trades={[]} />);
    for (const label of ["市值", "成本", "未实现"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });

  it("says nothing about realised P&L and offers no tab bar", () => {
    const { container } = render(<PositionDetail position={position()} trades={[]} />);
    expect(container.textContent).not.toMatch(/已实现/);
    expect(container.querySelector("[data-tabs]")).toBeNull();
  });

  it("shows only the ticker, since no endpoint carries a company name", () => {
    const { container } = render(<PositionDetail position={position()} trades={[]} />);
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/NVIDIA/i);
  });
});

describe("the baseline date", () => {
  it("shows it when the lot has one, labelled 基线日", () => {
    render(
      <PositionDetail position={position({ opening_date: "2026-01-01" })} trades={[]} />,
    );
    expect(screen.getByText(/基线日 2026-01-01/)).toBeInTheDocument();
  });

  it("never calls it 建仓于, which would misstate what it is", () => {
    const { container } = render(
      <PositionDetail position={position({ opening_date: "2026-01-01" })} trades={[]} />,
    );
    expect(container.textContent).not.toMatch(/建仓于/);
  });

  it("omits the row entirely when there is none", () => {
    const { container } = render(
      <PositionDetail position={position({ opening_date: null })} trades={[]} />,
    );
    expect(container.textContent).not.toMatch(/基线日/);
    // Not "未知" either: most lots have no baseline, and a column of
    // "unknown" is noise, not information.
    expect(container.textContent).not.toMatch(/未知/);
  });
});

describe("the price axis", () => {
  it("places stop, cost, price and target along it", () => {
    const { container } = render(
      <PositionDetail position={position()} trades={[]} />,
    );
    for (const k of ["stop", "cost", "price", "target"]) {
      expect(container.querySelector(`[data-axis="${k}"]`)).not.toBeNull();
    }
  });

  it("omits the stop marker when no stop is set", () => {
    const { container } = render(
      <PositionDetail position={position({ stop: null })} trades={[]} />,
    );
    expect(container.querySelector('[data-axis="stop"]')).toBeNull();
    expect(container.querySelector('[data-axis="target"]')).not.toBeNull();
  });

  it("omits the whole axis when the position has no quote", () => {
    const { container } = render(
      <PositionDetail
        position={position({ price: null, market_value: null, unrealized_pnl: null })}
        trades={[]}
      />,
    );
    expect(container.querySelector('[data-axis="price"]')).toBeNull();
  });
});

describe("the trades list", () => {
  const trades = [
    trade({ id: "a", trade_date: "2024-03-12", action: "buy" }),
    trade({ id: "b", trade_date: "2025-11-18", action: "sell", shares: 5, price: 612, net_amount: 3060 }),
    trade({ id: "c", trade_date: "2024-09-05", action: "buy", shares: 20, price: 452.3, net_amount: 9046 }),
  ];

  it("counts them in the heading", () => {
    render(<PositionDetail position={position()} trades={trades} />);
    expect(screen.getByText(/交易记录 · 3/)).toBeInTheDocument();
  });

  it("lists them newest first", () => {
    const { container } = render(
      <PositionDetail position={position()} trades={trades} />,
    );
    const dates = [...container.querySelectorAll("[data-trade-date]")].map(
      (e) => e.textContent,
    );
    expect(dates).toEqual(["2025-11-18", "2024-09-05", "2024-03-12"]);
  });

  it("distinguishes a buy from a sell", () => {
    render(<PositionDetail position={position()} trades={trades} />);
    expect(screen.getAllByText("BUY")).toHaveLength(2);
    expect(screen.getAllByText("SELL")).toHaveLength(1);
  });

  it("says so plainly when there are none", () => {
    const { container } = render(<PositionDetail position={position()} trades={[]} />);
    const list = container.querySelector("[data-trades]")!;
    expect(within(list as HTMLElement).getByText("没有交易记录")).toBeInTheDocument();
    expect(within(list as HTMLElement).getByText(/交易记录 · 0/)).toBeInTheDocument();
  });
});

describe("the URL carries two independent things", () => {
  it("selecting a position does not also filter the table to its account", () => {
    // Found by looking at the running app, not by any unit test: the
    // selection needs an account to identify the lot, and the filter bar
    // has an account of its own. Reading both from `account` meant opening
    // a position silently narrowed the table to that account -- filter
    // chip lit, count dropped, 清除筛选 offered, none of it asked for.
    const q = readQuery({ ticker: "NVDA", account: "Roth IRA" });
    expect(q.selection).toEqual({ ticker: "NVDA", account: "Roth IRA" });
    expect(q.filters.account).toBeUndefined();
  });

  it("still lets the table be filtered by account on its own", () => {
    const q = readQuery({ acct: "Chase" });
    expect(q.filters.account).toBe("Chase");
    expect(q.selection).toBeNull();
  });

  it("lets a filter and a selection coexist", () => {
    const q = readQuery({ acct: "Roth IRA", ticker: "NVDA", account: "Roth IRA" });
    expect(q.filters.account).toBe("Roth IRA");
    expect(q.selection?.ticker).toBe("NVDA");
  });

  it("ignores a guard value it does not recognise", () => {
    expect(readQuery({ guard: "nonsense" }).filters.guard).toBe("all");
  });

  it("takes the first value when a param is repeated", () => {
    expect(readQuery({ acct: ["A", "B"] }).filters.account).toBe("A");
  });
});

describe("links preserve what the URL already says", () => {
  const filters = { account: "Chase", q: "kw", guard: "flagged" as const };

  it("opening a position keeps the filters that are already applied", () => {
    // Otherwise filtering to an account and then clicking a row throws the
    // filter away, and the table underneath the panel silently repopulates.
    const u = new URL(selectHref(filters, "KWEB", "Chase 个人应税账户"), "http://x");
    expect(u.searchParams.get("acct")).toBe("Chase");
    expect(u.searchParams.get("q")).toBe("kw");
    expect(u.searchParams.get("guard")).toBe("flagged");
    expect(u.searchParams.get("ticker")).toBe("KWEB");
    expect(u.searchParams.get("account")).toBe("Chase 个人应税账户");
  });

  it("closing the panel keeps them too, and only drops the selection", () => {
    const u = new URL(closeHref(filters), "http://x");
    expect(u.searchParams.get("acct")).toBe("Chase");
    expect(u.searchParams.get("q")).toBe("kw");
    expect(u.searchParams.get("guard")).toBe("flagged");
    expect(u.searchParams.has("ticker")).toBe(false);
    expect(u.searchParams.has("account")).toBe(false);
  });

  it("leaves a bare /positions bare", () => {
    expect(closeHref({ guard: "all" })).toBe("/positions");
  });
});

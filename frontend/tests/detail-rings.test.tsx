/**
 * The rings inside the two detail panels.
 *
 * These carry the one thing this change actually adds. The overview shows
 * how the money splits across accounts and across buckets; nowhere does it
 * show what a single account is holding, or which accounts a single bucket
 * is spread over. That is what these two rings are.
 *
 * Each divides by ITS OWN total -- this account's priced value, this
 * bucket's value -- which on the buckets page is the THIRD denominator on
 * one screen, after the table's seven-bucket column and the ring below it.
 * Three questions, three answers, and the only thing keeping them from
 * reading as a contradiction is each saying which it answered.
 *
 * The fold matters more here than anywhere else: an account can easily
 * hold more than seven tickers. A folded row still gets a dot, in the
 * remainder's neutral colour -- it HAS an arc, it shares one. Drawing no
 * dot would make it look like the rows that genuinely have no arc, which
 * on these pages means something quite different.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { AccountDetail } from "@/app/accounts/AccountDetail";
import { BucketDetail } from "@/app/buckets/BucketDetail";
import { REST_COLOR } from "@/app/palette";
import type { Account, Position } from "@/lib/api";

afterEach(cleanup);

const ACCOUNT: Account = {
  id: "a1",
  name: "Chase 个人",
  tax_type: "taxable",
  created_at: "2026-01-01T00:00:00",
  position_count: 3,
};

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "NVDA",
    account: "Chase 个人",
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
    prev_price: 140,
    prev_price_as_of: "2026-08-11",
    day_change: 100,
    day_change_pct: 1,
    ...over,
  };
}

function asColor(value: string): string {
  const el = document.createElement("div");
  el.style.color = value;
  return el.style.color;
}

function arcShare(el: Element): number {
  return Number(el.getAttribute("stroke-dasharray")!.split(" ")[0]);
}

describe("the account panel's ring", () => {
  /** This account holds 50k of a 200k portfolio. A ring drawn to the
   *  portfolio's total would put NVDA at 12.5% instead of 50%, so the
   *  fixture separates the two denominators rather than letting them
   *  coincide. */
  const MINE = [
    position({ ticker: "NVDA", market_value: 25000 }),
    position({ ticker: "AAPL", market_value: 15000 }),
    position({ ticker: "MSFT", market_value: 10000 }),
  ];
  const OTHERS = [position({ account: "Roth IRA", ticker: "VTI", market_value: 150000 })];

  function renderPanel() {
    return render(<AccountDetail account={ACCOUNT} positions={[...MINE, ...OTHERS]} />);
  }

  it("splits by ticker over this account's own value", () => {
    const { container } = renderPanel();

    const arcs = [...container.querySelectorAll("[data-ring='holdings'] [data-slice]")];

    expect(arcs.map((a) => a.getAttribute("data-slice"))).toEqual([
      "NVDA",
      "AAPL",
      "MSFT",
    ]);
    // 25000 / 50000 -- this account's value, not the portfolio's 200000.
    expect(arcShare(arcs[0])).toBeCloseTo(50, 5);
  });

  it("writes down which denominator that is", () => {
    // Asserting the sentence, not merely that a ring exists. This is the
    // third denominator a reader meets, and one of them not saying so is
    // how the set of them becomes unreadable.
    const { container } = renderPanel();
    const note = container.querySelector("[data-ring-denominator]")!.textContent!;

    expect(note).toContain("这个账户");
    expect(note).toContain("$50,000.00");
  });

  it("centres on this account's value", () => {
    const { container } = renderPanel();
    const svg = container.querySelector("[data-ring='holdings'] svg")!;

    expect(svg.textContent).toContain("账户市值");
    expect(svg.textContent).toContain("$50,000.00");
  });

  it("gives every row a dot matching its own arc", () => {
    const { container } = renderPanel();

    for (const ticker of ["NVDA", "AAPL", "MSFT"]) {
      const dot = container
        .querySelector(`[data-holding='${ticker}']`)!
        .querySelector<HTMLElement>("[data-dot]")!;
      const arc = container.querySelector(
        `[data-ring='holdings'] [data-slice='${ticker}']`,
      )!;

      expect(asColor(dot.style.background), ticker).toBe(
        asColor(arc.getAttribute("stroke")!),
      );
    }
  });
});

describe("an account holding more tickers than there are colours", () => {
  /** Nine holdings, seven colours. */
  const NINE = Array.from({ length: 9 }, (_, i) =>
    position({ ticker: `T${i}`, market_value: 9000 - i * 1000 }),
  );

  it("draws at most seven arcs and never repeats a colour", () => {
    const { container } = render(<AccountDetail account={ACCOUNT} positions={NINE} />);

    const arcs = [...container.querySelectorAll("[data-ring='holdings'] [data-slice]")];
    const colors = arcs.map((a) => a.getAttribute("stroke"));

    expect(arcs.length).toBeLessThanOrEqual(7);
    // The size of the colour set, not the presence of a remainder: an
    // implementation that wrapped around the palette would still produce a
    // remainder segment and repeat colours anyway.
    expect(new Set(colors).size).toBe(arcs.length);
  });

  it("still lists the folded holdings, each with the remainder's grey dot", () => {
    // NOT "no dot". These three do have an arc -- they share the neutral
    // one -- and drawing nothing would make them look like a holding with
    // no arc at all, which is a different situation entirely.
    const { container } = render(<AccountDetail account={ACCOUNT} positions={NINE} />);

    for (const ticker of ["T6", "T7", "T8"]) {
      const row = container.querySelector(`[data-holding='${ticker}']`);
      expect(row, ticker).not.toBeNull();

      const dot = row!.querySelector<HTMLElement>("[data-dot]");
      expect(dot, ticker).not.toBeNull();
      expect(asColor(dot!.style.background), ticker).toBe(asColor(REST_COLOR));
    }
  });

  it("names how many the remainder stands for", () => {
    const { container } = render(<AccountDetail account={ACCOUNT} positions={NINE} />);

    expect(container.querySelector("[data-ring-denominator]")!.textContent).toContain(
      "其他 3 个",
    );
  });
});

describe("the bucket panel's ring", () => {
  /** This bucket is 40k of a 140k portfolio, spread over two accounts. */
  const HELD = [
    position({ ticker: "KWEB", account: "Roth IRA", bucket: "china", market_value: 30000 }),
    position({ ticker: "MCHI", account: "Chase 个人", bucket: "china", market_value: 10000 }),
  ];
  const OTHERS = [
    position({ ticker: "VTI", account: "Roth IRA", bucket: "broad", market_value: 100000 }),
  ];

  function renderPanel() {
    return render(<BucketDetail bucket="china" positions={[...HELD, ...OTHERS]} />);
  }

  it("splits by account over this bucket's own value", () => {
    const { container } = renderPanel();

    const arcs = [...container.querySelectorAll("[data-ring='bucket-accounts'] [data-slice]")];

    expect(arcs.map((a) => a.getAttribute("data-slice"))).toEqual([
      "Roth IRA",
      "Chase 个人",
    ]);
    // 30000 / 40000 -- this bucket's value, not the portfolio's 140000.
    expect(arcShare(arcs[0])).toBeCloseTo(75, 5);
  });

  it("writes down which denominator that is", () => {
    const { container } = renderPanel();
    const note = container.querySelector("[data-ring-denominator]")!.textContent!;

    expect(note).toContain("这个桶");
    expect(note).toContain("$40,000.00");
  });

  it("gives every account row a dot matching its own arc", () => {
    const { container } = renderPanel();

    for (const name of ["Roth IRA", "Chase 个人"]) {
      const dot = container
        .querySelector(`[data-account-share='${name}']`)!
        .querySelector<HTMLElement>("[data-dot]")!;
      const arc = container.querySelector(
        `[data-ring='bucket-accounts'] [data-slice='${name}']`,
      )!;

      expect(asColor(dot.style.background), name).toBe(
        asColor(arc.getAttribute("stroke")!),
      );
    }
  });
});

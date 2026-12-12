/**
 * The ring under the accounts table.
 *
 * It carries NO LEGEND. The table above it is the legend, which makes the
 * coloured dot at the head of each row the only thing tying a row to an
 * arc, and makes two things load-bearing that would otherwise be tidiness:
 *
 *   - the two orders disagree on purpose. The table is in the backend's
 *     `order_by(Account.name)`; the ring is by priced value descending. A
 *     fixture where they coincide cannot tell colour-by-key from
 *     colour-by-row.
 *   - a row with no arc gets no dot. An account that holds real shares
 *     none of which could be priced has a ROW but no share of a
 *     denominator built from priced value, and a dot beside it points at
 *     an arc that is not there.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { AccountsTable } from "@/app/accounts/AccountsTable";
import { Distribution } from "@/app/overview/Distribution";
import type { Account, Position } from "@/lib/api";

afterEach(cleanup);

function account(name: string, id: string, count: number): Account {
  return {
    id,
    name,
    tax_type: "taxable",
    created_at: "2026-01-01T00:00:00",
    position_count: count,
    ...{},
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
    prev_price: 140,
    prev_price_as_of: "2026-08-11",
    day_change: 100,
    day_change_pct: 1,
    ...over,
  };
}

/** Value order and name order deliberately disagree, and one account is
 *  held-but-unpriced.
 *
 *  By value:  Roth IRA 50000 > Chase 30000 > Fidelity 20000, E*TRADE none.
 *  By name:   Chase, E*TRADE, Fidelity, Roth IRA.
 *
 *  So Roth IRA draws first and is listed last -- the case that separates a
 *  key-bound palette from a row-indexed one. */
const ACCOUNTS: Account[] = [
  account("Chase", "a2", 1),
  account("E*TRADE", "a4", 1),
  account("Fidelity", "a3", 1),
  account("Roth IRA", "a1", 1),
];

const POSITIONS: Position[] = [
  position({ account: "Roth IRA", market_value: 50000, cost_basis: 40000 }),
  position({ account: "Chase", market_value: 30000, cost_basis: 25000 }),
  position({ account: "Fidelity", market_value: 20000, cost_basis: 18000 }),
  // Holds a real position; nothing about it could be priced.
  position({
    account: "E*TRADE",
    market_value: null,
    unrealized_pnl: null,
    price: null,
    day_change: null,
    prev_price: null,
  }),
];

function renderTable() {
  return render(<AccountsTable annual={null} accounts={ACCOUNTS} positions={POSITIONS} />);
}

/** The share an arc actually draws, off its dasharray. */
function arcShare(el: Element): number {
  return Number(el.getAttribute("stroke-dasharray")!.split(" ")[0]);
}

function row(container: HTMLElement, name: string): HTMLElement {
  return container.querySelector<HTMLElement>(`[data-account-row="${name}"]`)!;
}

/** jsdom rewrites an inline `background` to `rgb(...)` while an SVG
 *  `stroke` attribute stays the literal `#0f766e`. Comparing the two as
 *  written would fail on notation rather than on colour, so both go
 *  through the same normalisation. */
function asColor(value: string): string {
  const el = document.createElement("div");
  el.style.color = value;
  return el.style.color;
}

describe("the ring under the table", () => {
  it("draws one arc per priced account and no legend of its own", () => {
    const { container } = renderTable();

    const arcs = [...container.querySelectorAll("[data-ring='accounts'] [data-slice]")];

    // Largest first, and E*TRADE absent -- it has no share of a
    // denominator built from priced value.
    expect(arcs.map((a) => a.getAttribute("data-slice"))).toEqual([
      "Roth IRA",
      "Chase",
      "Fidelity",
    ]);
  });

  it("agrees with this page's own share column, read in the same breath", () => {
    // Both halves read in ONE case. Asserting the table is right and the
    // ring is right in two separate cases is exactly the shape that lets
    // the two denominators drift apart, each staying green on its own.
    const { container } = renderTable();

    const cell = row(container, "Fidelity").querySelector('[data-col="share"]')!;
    const arc = container.querySelector("[data-ring='accounts'] [data-slice='Fidelity']")!;

    // 20000 / 100000 priced.
    expect(cell.textContent).toBe("20.0%");
    expect(arcShare(arc)).toBeCloseTo(20, 5);
  });

  it("says which denominator it used", () => {
    const { container } = renderTable();

    expect(container.querySelector("[data-ring-denominator]")!.textContent).toContain(
      "全部账户的已定价市值",
    );
  });
});

describe("the dot at the head of each row", () => {
  it("matches the colour of that account's arc, not of its position in the table", () => {
    // Roth IRA is the FOURTH row and the FIRST arc. A row-indexed palette
    // gives it the fourth colour here and the first one there, and with no
    // legend nothing on screen would say which is wrong.
    const { container } = renderTable();

    for (const name of ["Roth IRA", "Chase", "Fidelity"]) {
      const dot = row(container, name).querySelector<HTMLElement>("[data-dot]")!;
      const arc = container.querySelector(
        `[data-ring='accounts'] [data-slice='${name}']`,
      )!;

      expect(asColor(dot.style.background), name).toBe(
        asColor(arc.getAttribute("stroke")!),
      );
    }
  });

  it("is absent on an account with no arc", () => {
    // Asserting only that the row EXISTS would pass an implementation that
    // draws it a dot pointing at nothing.
    const { container } = renderTable();

    expect(row(container, "E*TRADE")).not.toBeNull();
    expect(row(container, "E*TRADE").querySelector("[data-dot]")).toBeNull();
  });
});

describe("the same account across two pages", () => {
  it("keeps one colour on the overview's ring and on this one", () => {
    // Its own case, not inferred from "both call the same function". That
    // inference is what the two orders already broke once: the overview
    // orders by value, this table by name, and the only thing that makes
    // the colours agree is the key they are looked up by. A change that
    // reintroduced a row index on either side would leave every other case
    // in this file green.
    // NINE accounts, not four. With four both sides sort by value and
    // land on the same colours whatever they look them up by, so a
    // four-account fixture cannot fail. Past the seven categorical colours
    // the two answers separate: one wraps around the palette and repeats,
    // the other keeps the largest and folds the tail into one neutral
    // segment.
    const many = Array.from({ length: 9 }, (_, i) => ({
      account: account(`ACC${i}`, `id${i}`, 1),
      position: position({ account: `ACC${i}`, market_value: 9000 - i * 1000 }),
    }));
    const table = render(
      <AccountsTable annual={null}
        accounts={many.map((m) => m.account)}
        positions={many.map((m) => m.position)}
      />,
    );
    const overview = render(<Distribution positions={many.map((m) => m.position)} />);

    for (const { account: a } of many) {
      const name = a.name;
      const here = table.container.querySelector(
        `[data-ring='accounts'] [data-slice='${name}']`,
      )!;
      const there = overview.container.querySelector(`[data-slice='${name}']`);

      // A group folded into the remainder has no arc of its own on either
      // side; what must not happen is the two disagreeing about the ones
      // that do.
      if (!here || !there) {
        expect(Boolean(here), name).toBe(Boolean(there));
        continue;
      }
      expect(asColor(here.getAttribute("stroke")!), name).toBe(
        asColor(there.getAttribute("stroke")!),
      );
    }
  });
});

describe("an account that holds nothing", () => {
  /** Seven accounts holding positions, plus one holding nothing at all.
   *
   *  The empty one is where the two pages' candidate lists diverge: this
   *  table is built from the ACCOUNTS response and sees it, the overview is
   *  built from the POSITIONS response and cannot. Sitting exactly on the
   *  seven-colour boundary, that one extra candidate folds a real account
   *  into the remainder here while the overview still draws it in cat7. */
  const HOLDERS = Array.from({ length: 7 }, (_, i) => `ACC${i}`);
  const MIXED_ACCOUNTS = [
    ...HOLDERS.map((n, i) => account(n, `h${i}`, 1)),
    account("EMPTY", "h9", 0),
  ];
  const MIXED_POSITIONS = HOLDERS.map((n, i) =>
    position({ account: n, market_value: 7000 - i * 1000 }),
  );

  it("does not take a colour away from an account that holds something", () => {
    const table = render(
      <AccountsTable annual={null} accounts={MIXED_ACCOUNTS} positions={MIXED_POSITIONS} />,
    );
    const overview = render(<Distribution positions={MIXED_POSITIONS} />);

    for (const name of HOLDERS) {
      const here = table.container.querySelector(
        `[data-ring='accounts'] [data-slice='${name}']`,
      );
      const there = overview.container.querySelector(`[data-slice='${name}']`);

      expect(here, name).not.toBeNull();
      expect(asColor(here!.getAttribute("stroke")!), name).toBe(
        asColor(there!.getAttribute("stroke")!),
      );
    }
  });

  it("gets no dot, having no arc", () => {
    // It is the third kind of row with no arc, after the all-unpriced
    // account and the buckets page's unclassified. accountMoney([]) reports
    // value 0 rather than null -- holding nothing really is zero -- so the
    // "is it priced" test that covers the other kind passes here and a dot
    // would be drawn pointing at nothing.
    const { container } = render(
      <AccountsTable annual={null} accounts={MIXED_ACCOUNTS} positions={MIXED_POSITIONS} />,
    );

    expect(row(container, "EMPTY")).not.toBeNull();
    expect(row(container, "EMPTY").querySelector("[data-dot]")).toBeNull();
  });
});

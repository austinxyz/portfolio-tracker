/**
 * The narrow layout.
 *
 * The sidebar is 216px of fixed width and simply cannot be there at 390.
 * Hiding it is not enough on its own: hiding it without putting the
 * navigation somewhere else leaves a phone with no way to reach the other
 * page, which is worse than a cramped sidebar.
 *
 * These are structural assertions. jsdom applies no media queries, so what
 * is asserted here is that both structures exist and carry the right
 * responsive classes; whether the breakpoint fires is checked in a real
 * browser during the visual diff.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { ConsoleShell } from "@/app/ConsoleShell";
import { PositionsTable } from "@/app/positions/PositionsTable";
import type { Position, PortfolioSummary } from "@/lib/api";
import { SummaryCards } from "@/app/overview/SummaryCards";

afterEach(cleanup);

function shell() {
  return render(
    <ConsoleShell
      active="positions"
      positionCount={15}
      accountCount={6}
      stamp={{ asOf: "2026-08-11", ageDays: 0, olderCount: 0 }}
      title="持仓"
      count="15 个持仓"
      subtitle="点任一行。"
    >
      <p>content</p>
    </ConsoleShell>,
  );
}

describe("navigation at narrow widths", () => {
  it("offers a top bar as well as the sidebar", () => {
    const { container } = shell();
    expect(container.querySelector("[data-topbar]")).not.toBeNull();
  });

  it("shows exactly one of the two at any width", () => {
    const { container } = shell();
    const aside = container.querySelector("aside")!;
    const top = container.querySelector("[data-topbar]")!;
    expect(aside.className).toMatch(/max-md:hidden/);
    expect(top.className).toMatch(/md:hidden/);
  });

  // Was "reaches both destinations": the top bar carried two, matching a
  // sidebar that had two. Both grew to four together, and the top bar is
  // the only navigation a phone has -- an entry missing here is a view
  // that cannot be reached at all on that device.
  it("reaches all seven destinations from the top bar too", () => {
    const { container } = shell();
    const top = container.querySelector("[data-topbar]") as HTMLElement;
    const links = within(top).getAllByRole("link");
    expect(links).toHaveLength(7);
    expect(links.map((l) => l.textContent?.replace(/[0-9]+/g, "").trim())).toEqual([
      "总览",
      "账户",
      "桶",
      "持仓",
      "交易",
      "趋势",
      "构成",
    ]);
  });

  it("keeps the quote stamp reachable on a phone", () => {
    const { container } = shell();
    const top = container.querySelector("[data-topbar]") as HTMLElement;
    expect(top.textContent).toMatch(/2026-08-11/);
  });

  it("marks the current destination in the top bar as well", () => {
    const { container } = shell();
    const top = container.querySelector("[data-topbar]") as HTMLElement;
    const current = within(top).getByRole("link", { name: /持仓/ });
    expect(current).toHaveAttribute("aria-current", "page");
  });
});

const p: Position = {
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
};

describe("the table at narrow widths", () => {
  it("declares a min-width so the money columns are never crushed", () => {
    // Without it the eight columns compress until "$28,164.00" no longer
    // fits, which is a worse failure than having to scroll for it.
    render(<PositionsTable positions={[p]} />);
    const table = screen.getByRole("table") as HTMLTableElement;
    expect(table.style.minWidth).toBe("760px");
  });

  it("keeps a narrower floor when the panel narrows it", () => {
    render(<PositionsTable positions={[p]} narrow />);
    const table = screen.getByRole("table") as HTMLTableElement;
    expect(table.style.minWidth).toBe("600px");
  });

  it("sets the floor in exactly one place", () => {
    // A class and an inline style both targeting min-width means the
    // inline one silently wins, so a later responsive variant on the class
    // would read as applied and do nothing.
    render(<PositionsTable positions={[p]} />);
    expect(screen.getByRole("table").className).not.toMatch(/min-w-/);
  });
});

describe("the top bar as an accessibility surface", () => {
  it("is a nav landmark, because on a phone it is the only one", () => {
    // The sidebar's <nav> is display:none below md, so without this the
    // one navigation surface a phone user actually has is invisible to
    // landmark navigation.
    const { container } = shell();
    const top = container.querySelector("[data-topbar]")!;
    expect(top.querySelector("nav")).not.toBeNull();
  });

  it("names it, so two nav landmarks are tellable apart", () => {
    const { container } = shell();
    const top = container.querySelector("[data-topbar]")!;
    const sidebar = container.querySelector("aside nav")!;
    const a = top.querySelector("nav")!.getAttribute("aria-label");
    const b = sidebar.getAttribute("aria-label");
    expect(a).toBeTruthy();
    expect(b).toBeTruthy();
    expect(a).not.toBe(b);
  });
});

describe("the wordmark", () => {
  it("is one component, not two copies that can drift", () => {
    const { container } = shell();
    const marks = [...container.querySelectorAll("[data-wordmark]")];
    expect(marks).toHaveLength(2);
    expect(marks[0].innerHTML).toBe(marks[1].innerHTML);
  });
});

/**
 * The day stamp survives the narrow layout.
 *
 * It is the only thing on either layout that says which two trading days
 * the figure beside it compared, and the normal and stale states produce
 * numbers that look alike. Dropping it to save a line at 390 would leave
 * the phone showing an unlabelled number — the exact failure the stamp
 * exists to prevent — so the narrow treatment is to WRAP it under the
 * heading, never to hide it.
 *
 * Structural, like the rest of this file: jsdom runs no media queries, so
 * what is pinned here is that the stamp is present and carries no
 * hide-at-narrow class. Whether it wraps where the mock says is checked in
 * a browser during the visual diff.
 */
describe("the day stamp at narrow widths", () => {
  const summary: PortfolioSummary = {
    total_market_value: 546770.77,
    total_cost_basis: 341567.19,
    total_unrealized_pnl: 205203.58,
    positions_missing_price: 0,
    day_change: 1284.3,
    day_change_pct: 0.23,
    positions_with_day_data: 25,
    positions_up: 18,
    positions_down: 7,
    day_as_of: "2026-08-14",
    day_prev_as_of: "2026-08-13",
  };

  function cards() {
    return render(
      <SummaryCards
        summary={summary}
        positionCount={27}
        annual={null}
        today="2026-08-14"
      />,
    );
  }

  it("is still rendered, and not hidden at narrow widths", () => {
    cards();
    const stamp = screen.getByTestId("day-stamp");
    expect(stamp).toBeInTheDocument();
    expect(stamp.className).not.toMatch(/max-md:hidden/);
    expect(stamp.className).not.toMatch(/\bhidden\b/);
  });

  it("keeps the stamp on the day card's own basis line", () => {
    // It used to hang off a group heading that wrapped at narrow. The
    // heading is gone; the stamp now rides the day card's basis row, which
    // is where every other card states its basis too.
    const { container } = cards();
    const basis = screen
      .getByTestId("day-stamp")
      .closest("[data-basis]") as HTMLElement;
    expect(basis).toBeTruthy();
    expect(basis.closest("[data-card='day']")).toBeTruthy();
    expect(container.querySelector("[data-card='day']")).toBeTruthy();
  });
});

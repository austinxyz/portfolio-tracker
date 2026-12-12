/**
 * Two columns, and the one column the quiet days need.
 *
 * `Alerts` renders nothing at all when nothing is flagged — an existing and
 * deliberate choice, because an empty panel reads as broken rather than as
 * good news. Most days on this deployment are quiet ones, so a fixed
 * two-column grid would spend most of its life with 420px of nothing beside
 * the card.
 *
 * The layout therefore has TWO shapes, and both need a case. Testing only
 * the alerting one tests the state the owner sees least.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import type { Position } from "@/lib/api";
import { OverviewBody } from "@/app/overview/OverviewBody";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "AAPL", account: "Chase", current_shares: 10, avg_cost: 100,
    cost_basis: 1000, market_value: 1200, unrealized_pnl: 200,
    unrealized_pnl_pct: 20, status: "active", price: 120,
    price_as_of: "2026-08-11", price_age_days: 0, bucket: "blue_chip",
    stop: null, target1: null, target2: null, opening_date: null,
    prev_price: 119, prev_price_as_of: "2026-08-10", day_change: 10,
    day_change_pct: 0.8, ...over,
  };
}

/** Below its stop, so the panel has something to say. */
const ALERTING = position({ ticker: "KWEB", price: 26.92, stop: 28, market_value: 2692 });
/** Nothing set, nothing crossed. */
const QUIET = position({ ticker: "AAPL", stop: null, target1: null, target2: null });

describe("with something to report", () => {
  it("puts the alerts beside the distribution card", () => {
    render(<OverviewBody positions={[ALERTING]} mode="account" />);

    expect(screen.getByTestId("overview-body").dataset.columns).toBe("2");
    // The panel is titled 提醒 in this codebase. The design source calls it
    // 需要注意; renaming it is not part of this round, so the test asserts
    // what the component says rather than what the picture says.
    expect(screen.getByText("提醒")).toBeInTheDocument();
  });
});

describe("with nothing to report", () => {
  it("drops the column rather than leaving it empty", () => {
    // Asserted on the CONTAINER, not only on the absence of the panel. A
    // grid that still reserves the second track satisfies "no alerts" while
    // leaving exactly the gap this exists to remove.
    render(<OverviewBody positions={[QUIET]} mode="account" />);

    expect(screen.queryByText("提醒")).toBeNull();
    expect(screen.getByTestId("overview-body").dataset.columns).toBe("1");
  });
});

describe("what the narrow layout stacks", () => {
  it("puts the distribution card before the alerts in the DOM", () => {
    // jsdom runs no media queries, so the stacking itself is only visible in
    // a browser. What IS testable here is the thing that decides the stacked
    // order: source order. Swap the two children and the phone shows the
    // alerts above the card while every other case stays green.
    const { container } = render(<OverviewBody positions={[ALERTING]} mode="account" />);

    const body = container.querySelector("[data-testid='overview-body']")!;
    const kids = [...body.children];
    const ring = kids.findIndex((k) => k.querySelector("svg[aria-label='分布环形图']"));
    const alerts = kids.findIndex((k) => k.textContent?.includes("提醒"));

    expect(ring).toBeGreaterThanOrEqual(0);
    expect(alerts).toBeGreaterThan(ring);
  });
});

describe("the layout costs no client boundary", () => {
  it("leaves the repo with exactly one, the error page", () => {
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

describe("the overview page uses it", () => {
  it("renders OverviewBody rather than laying the two out itself", () => {
    // Nothing above can see which component the page mounts. Both shapes
    // could be right and the page still render the old stacked layout.
    const src = readFileSync(path.join(process.cwd(), "app/page.tsx"), "utf-8");

    expect(src).toContain("<OverviewBody positions={positions} mode={dist} />");
    expect(src).not.toContain("<Alerts");
  });
});

/**
 * The ring under the buckets table.
 *
 * Same shape as the accounts page's, over a DIFFERENT denominator, and
 * that difference is the whole of this group. The share column on this
 * page divides by the seven buckets; unclassified deliberately carries no
 * share, because giving it one puts it on the same footing as them and
 * then nobody ever files what is in it. The ring follows that column: the
 * seven are the denominator, unclassified has no arc.
 *
 * The cost is that this ring and the overview's bucket ring are drawn to
 * different proportions -- the overview divides by every account. That is
 * a direct consequence of two tables having had different denominators all
 * along, and both surfaces say which one they used.
 *
 * EVERY FIXTURE HERE CARRIES UNCLASSIFIED MONEY. Without it the seven-
 * bucket total and the whole-portfolio total are the same number, and a
 * ring built from the wrong one passes every assertion below.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { BucketsTable } from "@/app/buckets/BucketsTable";
import { summariseBuckets } from "@/app/buckets/summary";
import { Distribution } from "@/app/overview/Distribution";
import type { Position } from "@/lib/api";

afterEach(cleanup);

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

/** Three filed buckets summing to 100,000, plus 100,000 unfiled.
 *
 *  Chosen so the two candidate denominators differ by exactly a factor of
 *  two: a bucket that is 20% of the seven is 10% of everything. A ring
 *  built from the wrong total is off by a factor nothing else could
 *  produce, rather than by a rounding difference. */
const POSITIONS: Position[] = [
  position({ ticker: "AAA", bucket: "blue_chip", market_value: 50000 }),
  position({ ticker: "BBB", bucket: "broad", market_value: 30000 }),
  position({ ticker: "CCC", bucket: "china", market_value: 20000 }),
  position({ ticker: "DDD", bucket: null, market_value: 100000 }),
];

function renderTable() {
  return render(
    <BucketsTable summary={summariseBuckets(POSITIONS)} positions={POSITIONS} />,
  );
}

function arcShare(el: Element): number {
  return Number(el.getAttribute("stroke-dasharray")!.split(" ")[0]);
}

/** jsdom rewrites an inline `background` to `rgb(...)` while an SVG
 *  `stroke` attribute keeps the literal hex. Both go through the same
 *  normalisation so a mismatch means colour, not notation. */
function asColor(value: string): string {
  const el = document.createElement("div");
  el.style.color = value;
  return el.style.color;
}

describe("the ring under the table", () => {
  it("divides by the seven, agreeing with this page's share column", () => {
    // Both halves read in ONE case. Asserting "the table is right" and
    // "the ring is right" separately is exactly the shape that lets the two
    // drift, each staying green on its own -- and the failure it allows is
    // the same bucket showing two different percentages on one screen.
    const { container } = renderTable();

    const cell = container
      .querySelector("[data-bucket-row='china']")!
      .querySelector('[data-col="share"]')!;
    const arc = container.querySelector("[data-ring='buckets'] [data-slice='china']")!;

    // 20000 / 100000 filed. Over everything it would be 10%.
    expect(cell.textContent).toBe("20.0%");
    expect(arcShare(arc)).toBeCloseTo(20, 5);
  });

  it("says the denominator is the seven, and why it differs from the overview's", () => {
    const { container } = renderTable();
    const note = container.querySelector("[data-ring-denominator]")!.textContent!;

    expect(note).toContain("七桶");
    // The one thing a reader cannot work out alone: this ring and the
    // overview's bucket ring are drawn to different proportions on purpose.
    expect(note).toContain("总览");
  });

  it("centres on the seven buckets' value, not the portfolio's", () => {
    const { container } = renderTable();
    const svg = container.querySelector("[data-ring='buckets'] svg")!;

    expect(svg.textContent).toContain("七桶市值");
    expect(svg.textContent).toContain("$100,000.00");
  });
});

describe("unclassified", () => {
  it("has no arc on this ring", () => {
    const { container } = renderTable();

    expect(
      container.querySelector("[data-ring='buckets'] [data-slice='__unclassified__']"),
    ).toBeNull();
    expect(
      [...container.querySelectorAll("[data-ring='buckets'] [data-slice]")].map((a) =>
        a.getAttribute("data-slice"),
      ),
    ).toEqual(["blue_chip", "broad", "china"]);
  });

  it("has no dot on its row either", () => {
    // Its row exists and carries real money; what it does not have is a
    // share of the seven. Asserting only that the row is present would pass
    // an implementation that draws a dot pointing at an arc that is not
    // there.
    const { container } = renderTable();

    const row = container.querySelector("[data-unclassified]")!;
    expect(row).not.toBeNull();
    expect(row.querySelector("[data-dot]")).toBeNull();
  });
});

describe("the dots", () => {
  it("match each bucket's own arc", () => {
    const { container } = renderTable();

    for (const slug of ["blue_chip", "broad", "china"]) {
      const dot = container
        .querySelector(`[data-bucket-row='${slug}']`)!
        .querySelector<HTMLElement>("[data-dot]")!;
      const arc = container.querySelector(`[data-ring='buckets'] [data-slice='${slug}']`)!;

      expect(asColor(dot.style.background), slug).toBe(
        asColor(arc.getAttribute("stroke")!),
      );
    }
  });
});

describe("the same bucket on the overview", () => {
  it("keeps its colour despite the two rings using different denominators", () => {
    // Unclassified is appended after the seven and takes the warn palette
    // rather than a categorical colour, so it never shifts the ordering the
    // colours are assigned from. The proportions differ; the colours must
    // not.
    const here = renderTable();
    const there = render(<Distribution positions={POSITIONS} mode="bucket" />);

    for (const slug of ["blue_chip", "broad", "china"]) {
      const mine = here.container.querySelector(
        `[data-ring='buckets'] [data-slice='${slug}']`,
      )!;
      const theirs = there.container.querySelector(`[data-slice='${slug}']`)!;

      expect(asColor(mine.getAttribute("stroke")!), slug).toBe(
        asColor(theirs.getAttribute("stroke")!),
      );
      // And the shares really do differ, or this case proves nothing.
      expect(arcShare(mine), slug).not.toBeCloseTo(arcShare(theirs), 5);
    }
  });
});

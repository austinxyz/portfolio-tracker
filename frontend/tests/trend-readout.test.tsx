/**
 * Picking a point on the trend line, and what the readout then says.
 *
 * The one thing worth stating up front: the AMOUNT and the SEGMENT RETURN
 * are not the same population. The return divides by the comparable basket
 * -- the holdings priced at both ends of the segment -- while the amount is
 * every holding priced that day. They agree on almost every day, which is
 * why `outside_segment` exists: it is the only place a reader can see them
 * come apart, and this repository has paid $17,100 for the shape where two
 * bases agree until they suddenly do not.
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { TrendLine, type TrendPoint } from "../app/trend/TrendLine";
import { TrendReadout } from "../app/trend/TrendReadout";

// `globals: false` in this project's vitest config means testing-library
// never registers its own cleanup, so the previous case's DOM is still
// mounted when the next one queries.
afterEach(cleanup);

const WIDTH = 700;
const HEIGHT = 230;

function point(day: string, over: Partial<TrendPoint> = {}): TrendPoint {
  return {
    day,
    portfolio: 10,
    benchmarks: { SPY: 8, QQQ: 11 },
    break_before: false,
    value: 500_000,
    segment: 0.5,
    outside_segment: 0,
    ...over,
  };
}

// FOUR points, not three. The plotting area is 644 wide, so three points
// land on exact halves and "the marker is at the line's x" holds however
// either side rounds. Four makes the spacing non-terminating, which is
// what 160 trading days look like -- and it is where a browser found the
// marker writing a raw float against a polyline rounded to one decimal.
const POINTS = [
  point("2026-01-02", { portfolio: 0, segment: null, outside_segment: null }),
  point("2026-03-10", { portfolio: 6.2 }),
  point("2026-05-04", { portfolio: 9.1 }),
  point("2026-06-12", { portfolio: 12.4 }),
];

function line(over: Partial<Parameters<typeof TrendLine>[0]> = {}) {
  return render(
    <TrendLine
      points={POINTS}
      width={WIDTH}
      height={HEIGHT}
      hrefFor={(index) => `/trend?day=${POINTS[index].day}`}
      selectedIndex={null}
      {...over}
    />,
  );
}

/** The x the line itself is drawn at, read back out of the polyline rather
 *  than recomputed here. A test that recomputes the position agrees with a
 *  wrong implementation as readily as with a right one -- this page has
 *  already shipped ticks and a line that each derived their own x, under a
 *  test whose NAME said they shared one. */
function lineX(container: HTMLElement, index: number): number {
  const drawn = Array.from(container.querySelectorAll('[data-line="portfolio"]'))
    .flatMap((el) => (el.getAttribute("points") ?? "").trim().split(/\s+/))
    .filter(Boolean);
  return Number(drawn[index].split(",")[0]);
}

describe("every drawable point is clickable", () => {
  it("renders one clickable element per point", () => {
    const { container } = line();

    expect(container.querySelectorAll("[data-hit]")).toHaveLength(POINTS.length);
  });

  it("puts the point's own day in each link", () => {
    const { container } = line();
    const hits = Array.from(container.querySelectorAll("[data-hit]"));

    expect(hits.map((h) => h.closest("a")?.getAttribute("href"))).toEqual(
      POINTS.map((p) => `/trend?day=${p.day}`),
    );
  });

  it("keeps every hotspot reachable rather than hidden behind role=img", () => {
    // `role="img"` prunes an SVG's whole subtree from the accessibility
    // tree. The links would still be clickable with a mouse and invisible
    // to a screen reader -- and an href assertion cannot tell the two
    // apart, because the href is there either way.
    const { container } = line();

    expect(container.querySelectorAll('svg[role="img"]')).toHaveLength(0);
    expect(screen.getAllByRole("link")).toHaveLength(POINTS.length);
  });
});

describe("a hotspot covers the point it stands for", () => {
  // COVERAGE, not centre-equals-x. The first and last hotspots are clamped
  // inside the plotting area, so their centres are NOT their points --
  // measured on the mock, the first centre sits at 63 while x(0) is 44.
  // Asserting equality would redden at both ends, and the natural way to
  // "fix" that is to push the hotspots off the chart.
  it.each([0, 1, 2, 3])("covers point %i", (index) => {
    const { container } = line();
    const hit = container.querySelector(`[data-hit="${index}"]`)!;
    const left = Number(hit.getAttribute("x"));
    const right = left + Number(hit.getAttribute("width"));

    const at = lineX(container, index);
    expect(left).toBeLessThanOrEqual(at);
    expect(right).toBeGreaterThanOrEqual(at);
  });

  it("keeps every hotspot inside the plotting area", () => {
    const { container } = line();

    for (const hit of container.querySelectorAll("[data-hit]")) {
      expect(Number(hit.getAttribute("x"))).toBeGreaterThanOrEqual(44);
      expect(
        Number(hit.getAttribute("x")) + Number(hit.getAttribute("width")),
      ).toBeLessThanOrEqual(WIDTH - 12);
    }
  });
});

describe("the marker sits on the line", () => {
  it("puts the marker at the same x the line uses", () => {
    // Point 1 of four: 644/3 does not terminate, so this only passes if
    // both sides round identically rather than by arithmetic luck.
    const { container } = line({ selectedIndex: 1 });
    const marker = container.querySelector("[data-marker]")!;

    // Subtracted from each other, not each compared with a constant. This
    // chart has a left inset, so "the raw index proportion" and the real
    // position function are genuinely two different numbers -- comparing
    // both against a hand-computed constant would let an implementation
    // that used the wrong one pass while the two disagreed.
    expect(Number(marker.getAttribute("x1")) - lineX(container, 1)).toBe(0);
  });

  it("draws no marker when nothing is selected", () => {
    const { container } = line({ selectedIndex: null });

    expect(container.querySelector("[data-marker]")).toBe(null);
  });
});

function readout(over: Partial<TrendPoint> = {}, benchmarks = ["SPY", "QQQ"]) {
  return render(
    <TrendReadout
      point={point("2026-06-12", { portfolio: 12.4, value: 554_900, ...over })}
      benchmarks={benchmarks}
    />,
  );
}

const cell = (container: HTMLElement, name: string) =>
  container.querySelector(`[data-cell="${name}"]`);

describe("the readout gives each figure its own cell", () => {
  // Cell by cell. Reading the whole block's textContent and looking for a
  // mark lets a NEIGHBOUR satisfy the assertion -- the composition table
  // shipped `0.0%` in a share cell under a test that found the `—` in the
  // market-value cell beside it.
  it("gives the day", () => {
    const { container } = readout();
    expect(cell(container, "day")?.textContent).toContain("2026-06-12");
  });

  it("gives the cumulative return", () => {
    const { container } = readout();
    expect(cell(container, "cumulative")?.textContent).toContain("+12.4%");
  });

  it("gives the segment return", () => {
    const { container } = readout({ segment: 0.5 });
    expect(cell(container, "segment")?.textContent).toContain("+0.5%");
  });

  it("gives the amount", () => {
    const { container } = readout();
    expect(cell(container, "amount")?.textContent).toContain("$554,900.00");
  });

  it("gives every benchmark", () => {
    const { container } = readout();

    expect(cell(container, "bench:SPY")?.textContent).toContain("+8.0%");
    expect(cell(container, "bench:QQQ")?.textContent).toContain("+11.0%");
  });
});

describe("a segment that cannot be measured says so", () => {
  it("shows a dash in the segment cell", () => {
    const { container } = readout({ segment: null });

    expect(cell(container, "segment")?.textContent).toContain("—");
  });

  it("does not put a zero anywhere on the readout", () => {
    // `0.0%` is a claim that the portfolio did not move. The truth is that
    // this stretch could not be measured, and the two are different
    // statements that happen to occupy the same slot.
    const { container } = readout({ segment: null });

    expect(container.textContent).not.toContain("0.0%");
  });

  it("explains why the segment is missing", () => {
    const { container } = readout({ segment: null });

    expect(container.textContent).toContain("算不出来");
  });

  it("still gives the cumulative return", () => {
    // Chaining skipped the unmeasurable stretch; it did not lose the
    // return either side of it.
    const { container } = readout({ segment: null });

    expect(cell(container, "cumulative")?.textContent).toContain("+12.4%");
  });
});

describe("holdings inside the amount but outside the return", () => {
  it("says how many when there are any", () => {
    const { container } = readout({ outside_segment: 2 });
    const note = container.querySelector("[data-outside]")!;

    expect(note?.textContent).toContain("2");
    expect(note.textContent).toContain("未计入当段收益率");
  });

  it("says nothing when the basket covered everything priced", () => {
    const { container } = readout({ outside_segment: 0 });

    expect(container.querySelector("[data-outside]")).toBe(null);
  });

  it("says nothing when there is no segment to be outside of", () => {
    const { container } = readout({ segment: null, outside_segment: null });

    expect(container.querySelector("[data-outside]")).toBe(null);
  });

  it("scopes itself to the selected day", () => {
    // The page already carries a whole-range version of this disclosure.
    // Both appear at once and give DIFFERENT numbers, so each has to say
    // what it covers or one of them looks like an arithmetic error.
    const { container } = readout({ outside_segment: 2 });

    expect(container.querySelector("[data-outside]")!.textContent).toContain("这一天");
  });
});

describe("a response from an older backend", () => {
  it("renders without inventing figures for fields it did not send", () => {
    // Not a null test -- a MISSING KEY test. The two services deploy
    // separately, so the front end runs ahead of the back end for a while
    // on every release. `undefined !== null` is true, and `tsc` says
    // nothing about it: the type claims the key is there.
    const older = point("2026-06-12") as Partial<TrendPoint>;
    delete older.value;
    delete older.segment;
    delete older.outside_segment;

    const { container } = render(
      <TrendReadout point={older as TrendPoint} benchmarks={["SPY"]} />,
    );

    expect(cell(container, "amount")?.textContent).toContain("—");
    expect(cell(container, "segment")?.textContent).toContain("—");
    expect(container.textContent).not.toContain("undefined");
    expect(container.textContent).not.toContain("NaN");
    expect(container.querySelector("[data-outside]")).toBe(null);
  });
});

describe("the two exclusion sentences are told apart", () => {
  it("names its own scope in the per-point one", () => {
    const { container } = readout({ outside_segment: 2 });

    const text = container.querySelector("[data-outside]")!.textContent ?? "";
    expect(text).toContain("这一天");
    expect(text).not.toContain("整个区间");
  });
});

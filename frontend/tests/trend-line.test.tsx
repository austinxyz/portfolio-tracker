/**
 * The line, as a thing that only draws.
 *
 * Same division as the ring: the component is handed points that already
 * carry their value and knows nothing about time-weighting, denominators
 * or percentages. The arithmetic lives on the server, and having it in one
 * place is why the figure printed above the chart and the shape of the
 * chart cannot disagree.
 *
 * The one property worth its own test is the break. A series that skips
 * days must not be drawn through them: a straight run from either side of
 * the gap asserts the portfolio moved smoothly across days nobody can
 * price, which is precisely the claim the whole "skip, do not flatten"
 * rule exists to avoid.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { TrendLine } from "@/app/trend/TrendLine";

afterEach(cleanup);

const POINTS = [
  { day: "2026-03-02", portfolio: 0, benchmarks: { SPY: 0, QQQ: 0 }, break_before: false, value: 0, segment: null, outside_segment: null },
  { day: "2026-03-03", portfolio: 5, benchmarks: { SPY: 2, QQQ: 3 }, break_before: false, value: 0, segment: null, outside_segment: null },
  { day: "2026-03-06", portfolio: 8, benchmarks: { SPY: 3, QQQ: 5 }, break_before: true, value: 0, segment: null, outside_segment: null },
  { day: "2026-03-07", portfolio: 9, benchmarks: { SPY: 4, QQQ: 7 }, break_before: false, value: 0, segment: null, outside_segment: null },
];

describe("drawing the two series", () => {
  it("draws one polyline per unbroken run, for each series", () => {
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    // Two runs (03-02..03-03 and 03-06..03-07) for each of the two lines.
    expect(container.querySelectorAll("[data-line='portfolio']")).toHaveLength(2);
    // Two runs for EACH benchmark, so four in total. Asserting the total
    // alone would pass an implementation drawing one benchmark twice.
    expect(container.querySelectorAll("[data-benchmark='SPY']")).toHaveLength(2);
    expect(container.querySelectorAll("[data-benchmark='QQQ']")).toHaveLength(2);
  });

  it("does not draw across the break", () => {
    // The strong form: no single polyline may contain points from both
    // sides of the gap. Counting runs alone would pass an implementation
    // that drew two runs AND a joining segment.
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    for (const line of container.querySelectorAll("[data-line='portfolio']")) {
      const count = line.getAttribute("points")!.trim().split(/\s+/).length;
      expect(count).toBe(2);
    }
  });

  it("draws a single run when nothing is dropped", () => {
    const unbroken = POINTS.map((p) => ({ ...p, break_before: false, value: 0, segment: null, outside_segment: null }));

    const { container } = render(
      <TrendLine points={unbroken} width={700} height={230} />,
    );

    expect(container.querySelectorAll("[data-line='portfolio']")).toHaveLength(1);
  });

  it("renders at the size it is given", () => {
    const { container } = render(<TrendLine points={POINTS} width={330} height={170} />);
    const svg = container.querySelector("svg")!;

    expect(svg.getAttribute("width")).toBe("330");
    expect(svg.getAttribute("height")).toBe("170");
  });

  it("keeps every drawn coordinate inside the viewBox", () => {
    // jsdom does not lay anything out, so this is about the numbers the
    // component computes rather than what a browser would show.
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    for (const line of container.querySelectorAll("polyline")) {
      for (const pair of line.getAttribute("points")!.trim().split(/\s+/)) {
        const [x, y] = pair.split(",").map(Number);
        expect(x).toBeGreaterThanOrEqual(0);
        expect(x).toBeLessThanOrEqual(700);
        expect(y).toBeGreaterThanOrEqual(0);
        expect(y).toBeLessThanOrEqual(230);
      }
    }
  });

  it("says nothing at all when there is nothing to draw", () => {
    const { container } = render(<TrendLine points={[]} width={700} height={230} />);

    expect(container.querySelectorAll("polyline")).toHaveLength(0);
  });
});

describe("telling the two benchmarks apart", () => {
  it("gives each benchmark its own dash pattern", () => {
    // Dash pattern, not colour. A categorical colour means "a holding"
    // everywhere else in this console -- four rings and the table dots all
    // follow that -- so painting a benchmark with one reads as owning it.
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    const spy = container.querySelector("[data-benchmark='SPY']")!;
    const qqq = container.querySelector("[data-benchmark='QQQ']")!;

    const a = spy.getAttribute("stroke-dasharray");
    const b = qqq.getAttribute("stroke-dasharray");
    expect(a).toBeTruthy();
    expect(b).toBeTruthy();
    expect(a).not.toBe(b);
  });

  it("keeps both benchmarks out of the categorical palette", () => {
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    for (const line of container.querySelectorAll("[data-line='benchmark']")) {
      expect(line.getAttribute("stroke")).not.toMatch(/--color-cat[1-7]/);
    }
    // And the portfolio still is categorical, or the assertion above is
    // satisfied by a chart drawn entirely in grey.
    const own = container.querySelector("[data-line='portfolio']")!;
    expect(own.getAttribute("stroke")).toMatch(/--color-cat1/);
  });

  it("draws every benchmark it is given, not just the first", () => {
    const { container } = render(<TrendLine points={POINTS} width={700} height={230} />);

    const drawn = new Set(
      [...container.querySelectorAll("[data-benchmark]")].map((l) =>
        l.getAttribute("data-benchmark"),
      ),
    );
    expect(drawn).toEqual(new Set(["SPY", "QQQ"]));
  });

  it("draws only the benchmarks present on the points", () => {
    const oneOnly = POINTS.map((p) => ({ ...p, benchmarks: { SPY: p.benchmarks.SPY } }));

    const { container } = render(
      <TrendLine points={oneOnly} width={700} height={230} />,
    );

    expect(container.querySelectorAll("[data-benchmark='QQQ']")).toHaveLength(0);
    expect(container.querySelectorAll("[data-benchmark='SPY']")).toHaveLength(2);
  });
});

describe("the month ticks", () => {
  const ACROSS_MONTHS = [
    { day: "2026-01-28", portfolio: 0, benchmarks: { SPY: 0 }, break_before: false, value: 0, segment: null, outside_segment: null },
    { day: "2026-01-29", portfolio: 1, benchmarks: { SPY: 1 }, break_before: false, value: 0, segment: null, outside_segment: null },
    { day: "2026-02-03", portfolio: 2, benchmarks: { SPY: 2 }, break_before: false, value: 0, segment: null, outside_segment: null },
    { day: "2026-03-02", portfolio: 3, benchmarks: { SPY: 3 }, break_before: false, value: 0, segment: null, outside_segment: null },
  ];

  it("renders them as HTML, never as SVG text", () => {
    // A static assertion, and it is the ONLY form that reaches this. The
    // SVG is stretched with preserveAspectRatio="none", so text inside it
    // is horizontally distorted -- and `role="img"` prunes the whole
    // subtree from the accessibility tree, so a label in there is also
    // unreadable to a screen reader. Neither failure turns any rendering
    // test red.
    const { container } = render(
      <TrendLine points={ACROSS_MONTHS} width={700} height={230} />,
    );

    expect(container.querySelector("svg")!.querySelectorAll("text")).toHaveLength(0);

    const ticks = container.querySelectorAll("[data-month-tick]");
    expect(ticks.length).toBeGreaterThan(0);
    for (const tick of ticks) {
      expect(tick.closest("svg")).toBeNull();
    }
  });

  it("places each tick at the same fraction the line uses", () => {
    const { container } = render(
      <TrendLine points={ACROSS_MONTHS} width={700} height={230} />,
    );

    const feb = [...container.querySelectorAll("[data-month-tick]")].find(
      (t) => t.textContent === "2月",
    )!;
    // The fraction the LINE uses, which is not the raw index fraction: the
    // drawing area is inset by PAD, so index 0 sits at 6.3% and not at 0.
    // Placing ticks on the raw fraction leaves every label drifting left
    // of the point it names, worst at the start of the series.
    const line = container.querySelector("[data-line='portfolio']")!;
    const thirdPointX = Number(
      line.getAttribute("points")!.trim().split(/\s+/)[2].split(",")[0],
    );
    // Compared numerically: the polyline coordinate is rounded to one
    // decimal when serialised, so an exact string match would be asserting
    // that rounding rather than the alignment.
    expect(Number((feb as HTMLElement).style.left.replace("%", ""))).toBeCloseTo(
      (thirdPointX / 700) * 100,
      1,
    );
  });

  it("labels the first drawn day of the month", () => {
    const { container } = render(
      <TrendLine points={ACROSS_MONTHS} width={700} height={230} />,
    );

    expect(
      [...container.querySelectorAll("[data-month-tick]")].map((t) => t.textContent),
    ).toEqual(["2月", "3月"]);
  });
});

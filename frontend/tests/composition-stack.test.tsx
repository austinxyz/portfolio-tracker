/**
 * The stacked area chart.
 *
 * It is fed ABSOLUTE market values and normalises in the browser, so both
 * views come off one series rather than two that could disagree. The
 * control-group case below is the only assertion that pins the share view
 * as decoupled from price moves: "the layers sum to 100%" holds for an
 * implementation drawing entirely the wrong thing.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { CompositionStack } from "@/app/composition/CompositionStack";
import type { CompositionOut } from "@/lib/api";

afterEach(cleanup);

/** Colours handed in, never derived here. `ringSegments` assigns by RANK,
 *  so a surface building its own candidate set gives an account a colour
 *  the accounts page does not -- a defect this repository has shipped. */
const COLOR_OF = (group: string) => `var(--color-${group})`;

/** Layers keep their proportions; only the scale changes. */
function series(scale: number): CompositionOut {
  return {
    points: [
      { day: "2026-01-02", groups: { broad: 200 * scale, china: 100 * scale } },
      { day: "2026-01-05", groups: { broad: 240 * scale, china: 100 * scale } },
    ],
    groups: ["broad", "china"],
    never_priced: 0,
    never_priced_cost: 0,
  };
}

const polys = (c: HTMLElement) =>
  [...c.querySelectorAll("polygon")].map((p) => p.getAttribute("points"));

const ticks = (c: HTMLElement) =>
  [...c.querySelectorAll("[data-ytick]")].map((t) => t.textContent);

/** y of the stack's top edge on the first and last day. */
function topEdge(c: HTMLElement): [number, number] {
  const layers = [...c.querySelectorAll("polygon")];
  const top = layers[layers.length - 1]!.getAttribute("points")!.split(" ");
  // Second half of the ring is the top edge, reversed: last entry is day 0.
  const half = top.length / 2;
  const upper = top.slice(half);
  return [Number(upper[upper.length - 1]!.split(",")[1]), Number(upper[0]!.split(",")[1])];
}

describe("the share view is decoupled from what the market did", () => {
  it("draws the same picture whether the portfolio doubled or halved", () => {
    // Same proportions, totals 2x apart. A share view that leaked the
    // scale in anywhere -- a fixed denominator, a first-day denominator --
    // draws two different pictures here.
    const up = render(
      <CompositionStack data={series(2)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );
    const upShapes = polys(up.container);
    cleanup();

    const down = render(
      <CompositionStack data={series(0.5)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(polys(down.container)).toEqual(upShapes);
  });

  it("reads out a different scale in the absolute view", () => {
    // The other half -- but NOT as a different SHAPE. The absolute axis
    // scales itself to the window's peak, so doubling every layer draws
    // the identical polygons and moves only the numbers beside them. The
    // spec first said "visibly different picture"; that was imprecise and
    // this test is what caught it.
    const up = render(
      <CompositionStack data={series(2)} axis="abs" markIndex={null} colorOf={COLOR_OF} />,
    );
    const upTicks = ticks(up.container);
    cleanup();

    const down = render(
      <CompositionStack data={series(0.5)} axis="abs" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(ticks(down.container)).not.toEqual(upTicks);
  });

  it("keeps the share view's scale readout identical too", () => {
    // And the share axis does NOT move: 0/50/100 whatever the money did.
    // Without this, "the polygons matched" could coexist with an axis
    // quietly reporting dollars on a chart of percentages.
    const up = render(
      <CompositionStack data={series(2)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );
    const upTicks = ticks(up.container);
    cleanup();

    const down = render(
      <CompositionStack data={series(0.5)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(ticks(down.container)).toEqual(upTicks);
    expect(upTicks).toEqual(["100%", "50%", "0%"]);
  });
});

describe("growth within one window", () => {
  // The real reason both views exist. `series(1)` grows from 300 to 340.
  it("lifts the top edge in the absolute view", () => {
    const { container } = render(
      <CompositionStack data={series(1)} axis="abs" markIndex={null} colorOf={COLOR_OF} />,
    );

    const [first, last] = topEdge(container);
    expect(last).toBeLessThan(first); // smaller y = higher on screen
  });

  it("holds the top edge flat in the share view", () => {
    const { container } = render(
      <CompositionStack data={series(1)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    const [first, last] = topEdge(container);
    expect(last).toBeCloseTo(first, 5);
    expect(last).toBeCloseTo(0, 5); // pinned to the top of the box
  });
});

describe("layer order", () => {
  /** Values chosen so the last day's ranking is the REVERSE of the
   *  alphabetical order of the names. A fixture where the two agree cannot
   *  tell "sorted by value" from "sorted by name" -- or from "not sorted
   *  at all", which is how a sort probe in this repository once stayed
   *  green across 518 tests. */
  const scrambled: CompositionOut = {
    points: [
      { day: "2026-01-02", groups: { alpha: 10, beta: 20, gamma: 30 } },
      { day: "2026-01-05", groups: { alpha: 10, beta: 200, gamma: 3000 } },
    ],
    groups: ["gamma", "beta", "alpha"],
    never_priced: 0,
    never_priced_cost: 0,
  };

  it("draws the layers in the order the payload gives", () => {
    const { container } = render(
      <CompositionStack data={scrambled} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(
      [...container.querySelectorAll("polygon")].map((p) =>
        p.getAttribute("data-layer"),
      ),
    ).toEqual(["gamma", "beta", "alpha"]);
  });
});

describe("colour comes from outside", () => {
  it("paints each layer with the colour it is handed", () => {
    const { container } = render(
      <CompositionStack data={series(1)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    const fills = [...container.querySelectorAll("polygon")].map((p) =>
      p.getAttribute("fill"),
    );
    expect(fills).toEqual(["var(--color-broad)", "var(--color-china)"]);
  });
});

describe("the axis labels", () => {
  it("reads percentages in one view and dollars in the other", () => {
    const share = render(
      <CompositionStack data={series(1)} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );
    const shareTicks = ticks(share.container);
    cleanup();

    const abs = render(
      <CompositionStack data={series(1)} axis="abs" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(shareTicks.every((t) => t!.includes("%"))).toBe(true);
    expect(ticks(abs.container).every((t) => t!.includes("$"))).toBe(true);
  });

  it("keeps every label out of the SVG", () => {
    // Static, and the only form that reaches this. `preserveAspectRatio=
    // "none"` squashes SVG text horizontally and it stays READABLE, so a
    // rendering test -- and a person glancing at it -- would not notice.
    for (const axis of ["share", "abs"] as const) {
      const { container } = render(
        <CompositionStack data={series(1)} axis={axis} markIndex={null} colorOf={COLOR_OF} />,
      );
      expect(container.querySelector("svg")!.querySelectorAll("text")).toHaveLength(0);
      // And labels really are rendered, so the line above is not passing
      // because the chart has no labels anywhere.
      expect(ticks(container).length).toBeGreaterThan(0);
      cleanup();
    }
  });
});

describe("a day nothing can be priced on", () => {
  /** Every lot outside its span that day. The service does not emit this
   *  today -- `grouped` only holds days something contributed to -- but
   *  the two services deploy separately, so "the server never sends that"
   *  is not a premise this component may hold. Same reasoning as the
   *  window-start guard on the server. */
  const withHole: CompositionOut = {
    points: [
      { day: "2026-01-02", groups: { broad: 200, china: 100 } },
      { day: "2026-01-05", groups: {} },
      { day: "2026-01-06", groups: { broad: 240, china: 100 } },
    ],
    groups: ["broad", "china"],
    never_priced: 0,
    never_priced_cost: 0,
  };

  it("puts no NaN in the polygon points", () => {
    // 0/0 is the natural spelling of the share view's normalisation, and
    // a single NaN coordinate makes the whole polygon vanish -- silently,
    // with no error anywhere.
    for (const axis of ["share", "abs"] as const) {
      const { container } = render(
        <CompositionStack data={withHole} axis={axis} markIndex={null} colorOf={COLOR_OF} />,
      );

      const coords = [...container.querySelectorAll("polygon")].map((p) =>
        p.getAttribute("points"),
      );
      expect(coords).toHaveLength(2);
      for (const c of coords) {
        expect(c).not.toContain("NaN");
        expect(c).not.toContain("Infinity");
      }
      cleanup();
    }
  });

  it("draws that day as a flat gap rather than dropping it", () => {
    // The day still occupies its x step: skipping it would compress the
    // axis and silently misdate everything after it.
    const { container } = render(
      <CompositionStack data={withHole} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    const first = container.querySelector("polygon")!.getAttribute("points")!;
    expect(first.split(" ")).toHaveLength(6); // 3 days, bottom + top
  });
});

describe("the time axis", () => {
  /** Two months of trading days, so month boundaries exist to label. */
  const spanning: CompositionOut = {
    points: [
      { day: "2026-01-02", groups: { broad: 100 } },
      { day: "2026-01-30", groups: { broad: 110 } },
      { day: "2026-02-02", groups: { broad: 120 } },
      { day: "2026-02-27", groups: { broad: 130 } },
      { day: "2026-03-02", groups: { broad: 140 } },
    ],
    groups: ["broad"],
    never_priced: 0,
    never_priced_cost: 0,
  };

  it("labels the months on the horizontal axis", () => {
    // 166 trading days with no dates on them cannot answer "when did this
    // swell", which is the question the page exists for.
    const { container } = render(
      <CompositionStack data={spanning} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    const labels = [...container.querySelectorAll("[data-xtick]")].map(
      (t) => t.textContent,
    );
    expect(labels.length).toBeGreaterThan(0);
    expect(labels.join()).toMatch(/月/);
  });

  it("keeps them out of the SVG like every other label", () => {
    const { container } = render(
      <CompositionStack data={spanning} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    expect(container.querySelector("svg")!.querySelectorAll("text")).toHaveLength(0);

    const ticks = [...container.querySelectorAll("[data-xtick]")];
    expect(ticks.length).toBeGreaterThan(0);
    // CONTAINMENT, not just "no <text>". A <span> moved inside the <svg>
    // is neither a <text> element nor missing, so both assertions above
    // hold while the labels sit in the stretched coordinate system and get
    // squashed. An evaluator proved that gap by making exactly that
    // change and watching all 14 tests stay green.
    for (const tick of ticks) expect(tick.closest("svg")).toBeNull();
  });

  it("places each tick at the fraction the stack uses for that day", () => {
    // The load-bearing one. This repository has shipped a chart whose
    // ticks used the raw index fraction while the line used an inset
    // scale -- every label sat slightly off its own day, and the test
    // asserting it encoded the same wrong assumption.
    //
    // Derived from the polygon rather than restated: whatever x() is, the
    // tick has to agree with it.
    const { container } = render(
      <CompositionStack data={spanning} axis="share" markIndex={null} colorOf={COLOR_OF} />,
    );

    const pts = container
      .querySelector("polygon")!
      .getAttribute("points")!
      .split(" ")
      .slice(0, spanning.points.length)
      .map((p) => Number(p.split(",")[0]));

    for (const tick of container.querySelectorAll("[data-xtick]")) {
      const index = Number(tick.getAttribute("data-xtick"));
      const expected = (pts[index] / 700) * 100;
      const actual = Number((tick as HTMLElement).style.left.replace("%", ""));
      expect(actual).toBeCloseTo(expected, 2);
    }
  });
});

describe("the selected day is marked on the chart", () => {
  /** Two months, so at least one month tick exists to compare against. */
  const LONG: CompositionOut = {
    points: [
      { day: "2026-01-02", groups: { broad: 100 } },
      { day: "2026-01-20", groups: { broad: 110 } },
      { day: "2026-02-03", groups: { broad: 120 } },
      { day: "2026-02-17", groups: { broad: 130 } },
      { day: "2026-03-02", groups: { broad: 140 } },
    ],
    groups: ["broad"],
    never_priced: 0,
    never_priced_cost: 0,
  };

  const mark = (c: HTMLElement) => c.querySelector("[data-daymark]");

  it("draws nothing when no day is selected", () => {
    const { container } = render(
      <CompositionStack data={LONG} axis="abs" colorOf={COLOR_OF} markIndex={null} />,
    );

    expect(mark(container)).toBeNull();
  });

  it("stands at the selected day", () => {
    const { container } = render(
      <CompositionStack data={LONG} axis="abs" colorOf={COLOR_OF} markIndex={2} />,
    );

    // Index 2 of 5 points, on a 700-unit box: (700 * 2) / 4.
    expect(mark(container)?.getAttribute("x1")).toBe("350.0");
  });

  it("stands where the month tick for the same day stands", () => {
    // The assertion that matters, and it compares the two positions DIRECTLY
    // rather than each against a constant. The sibling trend chart shipped a
    // real misalignment because the line and the ticks each computed their
    // own x -- and the test that "checked" it had copied the line's wrong
    // assumption into its expected value, so it passed throughout.
    const { container } = render(
      <CompositionStack data={LONG} axis="abs" colorOf={COLOR_OF} markIndex={2} />,
    );

    const tick = container.querySelector<HTMLElement>('[data-xtick="2"]');
    expect(tick).not.toBeNull();

    const markPercent = (Number(mark(container)?.getAttribute("x1")) / 700) * 100;
    expect(markPercent.toFixed(3)).toBe(parseFloat(tick!.style.left).toFixed(3));
  });

  it("stands at the left edge on the first day", () => {
    const { container } = render(
      <CompositionStack data={LONG} axis="abs" colorOf={COLOR_OF} markIndex={0} />,
    );

    expect(mark(container)?.getAttribute("x1")).toBe("0.0");
  });
});

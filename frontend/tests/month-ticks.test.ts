/**
 * Where the month labels go, as arithmetic.
 *
 * A pure function, tested apart from any rendering: the axis is the one
 * part of this chart with a rule complicated enough to get quietly wrong,
 * and jsdom cannot see where anything actually lands anyway.
 *
 * Two of these cases exist because a careless fixture cannot tell the
 * right implementation from the wrong one -- see the thinning tests.
 */

import { describe, it, expect } from "vitest";

import { monthTicks, TICK_LIMIT } from "@/app/trend/monthTicks";

/** Points on the given ISO days, with the shape the chart is handed. */
function on(days: string[]) {
  return days.map((day) => ({
    day,
    portfolio: 0,
    benchmarks: {},
    break_before: false,
  }));
}

describe("where a month's tick lands", () => {
  it("marks the first DRAWN trading day of the month, not the 1st", () => {
    // February opens on a weekend here, and 02-02 was not drawn at all --
    // so the tick belongs on 02-03. Anchoring to the calendar first of the
    // month would put the label at a position no point occupies.
    const points = on([
      "2026-01-28", "2026-01-29", "2026-01-30",
      "2026-02-03", "2026-02-04",
      "2026-03-02",
    ]);

    const ticks = monthTicks(points);

    expect(ticks.find((t) => t.label === "2月")!.index).toBe(3);
  });

  it("does not mark the first month", () => {
    // It sits on the left edge, where the 0% axis label already is, and
    // the headline states the opening date anyway.
    const points = on(["2026-01-28", "2026-01-29", "2026-02-03"]);

    const ticks = monthTicks(points);

    expect(ticks.map((t) => t.label)).toEqual(["2月"]);
  });

  it("returns nothing when the series never leaves its first month", () => {
    expect(monthTicks(on(["2026-01-05", "2026-01-06", "2026-01-07"]))).toEqual([]);
  });

  it("returns nothing for an empty series", () => {
    expect(monthTicks([])).toEqual([]);
  });
});

describe("thinning past the limit", () => {
  /** One drawn day per month, `count` months running from January. */
  function monthly(count: number) {
    return on(
      Array.from({ length: count }, (_, i) => `2026-${String(i + 1).padStart(2, "0")}-05"`.slice(0, 10)),
    );
  }

  it("counts back from the last month, so the newest one survives", () => {
    // NINE months, giving eight candidates once January is dropped. That
    // number is chosen so the two plausible implementations disagree:
    // with step 2, counting forward keeps Feb/Apr/Jun/Aug and DROPS the
    // last month, counting backward keeps Mar/May/Jul/Sep and keeps it.
    // At seven candidates both produce the same answer, and a fixture
    // built that way cannot tell them apart.
    const ticks = monthTicks(monthly(9));

    expect(ticks.length).toBeLessThanOrEqual(TICK_LIMIT);
    expect(ticks[ticks.length - 1].label).toBe("9月");
    expect(ticks.map((t) => t.label)).toEqual(["3月", "5月", "7月", "9月"]);
  });

  it("keeps every month when there are few enough", () => {
    const ticks = monthTicks(monthly(5));

    expect(ticks.map((t) => t.label)).toEqual(["2月", "3月", "4月", "5月"]);
  });

  it("never exceeds the limit, however long the series", () => {
    const ticks = monthTicks(monthly(12));

    expect(ticks.length).toBeLessThanOrEqual(TICK_LIMIT);
    expect(ticks[ticks.length - 1].label).toBe("12月");
  });
});

/**
 * Which colour a slice gets, and what happens when there are more slices
 * than colours.
 *
 * These rings carry NO LEGEND — the table above each one is the legend, and
 * a coloured dot on every row is the only thing connecting a row to its arc.
 * That makes two properties load-bearing rather than tidy:
 *
 *   1. the colour follows the GROUP, not its position in whatever list is
 *      being rendered, because the table is ordered by name and the ring by
 *      value;
 *   2. no two arcs in one ring share a colour, because a repeat silently
 *      breaks the correspondence with nothing on screen to say so.
 */

import { describe, it, expect } from "vitest";

import { CATEGORICAL } from "@/app/tokens";
import { REST_COLOR, ringSegments } from "@/app/palette";

/** Value order and name order deliberately disagree.
 *
 * Roth IRA is the largest and would be drawn first; alphabetically it is
 * last. A fixture where the two orders coincide cannot tell a by-key
 * implementation from a by-index one. */
const FOUR = [
  { key: "Roth IRA", value: 40286.75 },
  { key: "Chase", value: 30000 },
  { key: "Fidelity", value: 20000 },
  { key: "E*TRADE", value: 10000 },
];

describe("colour follows the group, not the row it sits in", () => {
  it("gives the same colour however the caller orders its own list", () => {
    const byValue = ringSegments(FOUR);
    const byName = ringSegments([...FOUR].sort((a, b) => a.key.localeCompare(b.key)));

    for (const { key } of FOUR) {
      expect(byName.colorOf(key), key).toBe(byValue.colorOf(key));
    }
  });

  it("draws the largest first regardless of the order it was handed", () => {
    const shuffled = ringSegments([...FOUR].sort((a, b) => a.key.localeCompare(b.key)));

    expect(shuffled.segments.map((s) => s.key)).toEqual([
      "Roth IRA",
      "Chase",
      "Fidelity",
      "E*TRADE",
    ]);
  });
});

describe("more groups than colours", () => {
  const NINE = Array.from({ length: 9 }, (_, i) => ({
    key: `T${i}`,
    value: 100 - i * 10,
  }));

  it("never draws two arcs in the same colour", () => {
    // Asserted on the SIZE OF THE COLOUR SET, not on the presence of a
    // segment called "other". An implementation that still wraps around the
    // palette can produce that segment and repeat colours anyway.
    const { segments } = ringSegments(NINE);

    expect(segments.length).toBeLessThanOrEqual(CATEGORICAL.length);
    expect(new Set(segments.map((s) => s.color)).size).toBe(segments.length);
  });

  it("puts the remainder in one neutral segment that is not a category", () => {
    const { segments } = ringSegments(NINE);
    const last = segments[segments.length - 1];

    expect(last.key).toBe("__rest__");
    expect(last.count).toBe(3);
    // Neutral, not a categorical colour: "other" is not a category, and a
    // categorical colour would read as one.
    expect(last.color).toBe(REST_COLOR);
    expect(CATEGORICAL as readonly string[]).not.toContain(last.color);
  });

  it("sums the remainder rather than dropping it", () => {
    const { segments } = ringSegments(NINE);
    const last = segments[segments.length - 1];

    // T6 + T7 + T8 = 40 + 30 + 20
    expect(last.value).toBe(90);
  });

  it("still answers colorOf for a group folded into the remainder", () => {
    // Those rows keep a dot — they DO have an arc, just a shared one.
    const { colorOf } = ringSegments(NINE);

    expect(colorOf("T8")).toBe(REST_COLOR);
  });
});

describe("groups within the palette", () => {
  it("makes no remainder segment at all", () => {
    // The other branch. Without it, an implementation that always emits a
    // remainder passes every case above.
    const { segments } = ringSegments(FOUR);

    expect(segments).toHaveLength(4);
    expect(segments.map((s) => s.key)).not.toContain("__rest__");
    expect(segments.map((s) => s.color)).not.toContain(REST_COLOR);
  });
});

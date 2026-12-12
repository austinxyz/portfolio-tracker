/**
 * The rows behind the two rings and the table between them.
 *
 * One pure function builds them, and that is the point: both rings and both
 * table layouts read the same array, so "the two rings fold the same set" and
 * "the two layouts show the same figures" are structural rather than rules
 * somebody has to remember.
 */

import { describe, expect, it } from "vitest";

import { compareRows } from "../app/composition/compare";

const REST = "#cbd5e1";
const CAT = ["#c1", "#c2", "#c3", "#c4", "#c5", "#c6", "#c7"];

/** Rank inside the layer order, with everything past the palette neutral --
 *  the rule the page applies to the stacked bands. */
const colorOf = (groups: string[]) => (g: string) => {
  const rank = groups.indexOf(g);
  return rank >= 0 && rank < CAT.length ? CAT[rank] : REST;
};

/** Unwraps to the rows. The function also returns both totals, which the
 *  ring centres need -- see the totals suite at the bottom. */
const build = (groups: string[], a: Record<string, number>, b: Record<string, number>) =>
  result(groups, a, b).rows;

const result = (groups: string[], a: Record<string, number>, b: Record<string, number>) =>
  compareRows({
    groups,
    a,
    b,
    colorOf: colorOf(groups),
    restColor: REST,
    labelOf: (g) => g,
  });

describe("the rows are the union of the two days", () => {
  it("keeps a group that only the selected day has", () => {
    // Sold out during the year: present on the left, gone on the right.
    const rows = build(["broad", "china"], { broad: 300, china: 40 }, { broad: 500 });

    const china = rows.find((r) => r.key === "china");
    expect(china?.a).toBe(40);
    // null, not 0 -- "not in the portfolio" is a different claim from "worth
    // nothing", and the table renders them differently.
    expect(china?.b).toBeNull();
  });

  it("keeps a group that only the latest day has", () => {
    // Opened during the year: the other direction, and a fixture with only
    // one direction cannot tell a union from a left join.
    const rows = build(["broad", "lev"], { broad: 300 }, { broad: 500, lev: 60 });

    const lev = rows.find((r) => r.key === "lev");
    expect(lev?.a).toBeNull();
    expect(lev?.b).toBe(60);
  });

  it("drops a group neither day has", () => {
    const rows = build(["broad", "china"], { broad: 300 }, { broad: 500 });

    expect(rows.map((r) => r.key)).toEqual(["broad"]);
  });
});

describe("a group worth zero is present, not absent", () => {
  it("keeps an explicit zero as zero", () => {
    // The case that separates `=== null` from `!value`. A falsy check folds
    // these two states together, and the table then renders a dash for a
    // group that really was in the portfolio at zero.
    const rows = build(["broad", "china"], { broad: 300, china: 0 }, { broad: 500, china: 40 });

    const china = rows.find((r) => r.key === "china");
    expect(china?.a).toBe(0);
    expect(china?.a).not.toBeNull();
  });
});

describe("the row order is the layer order, untouched", () => {
  it("keeps the order it was handed", () => {
    // The input order is deliberately NOT the order any sort would produce:
    // ascending by value, and not alphabetical. A fixture already in the
    // expected order cannot tell "kept" from "sorted" -- a probe removing a
    // sort in this repository once left 518 tests green for exactly that
    // reason.
    const groups = ["small", "medium", "large"];
    const rows = build(groups, { small: 1, medium: 10, large: 100 },
                       { small: 2, medium: 20, large: 200 });

    expect(rows.map((r) => r.key)).toEqual(["small", "medium", "large"]);
  });
});

describe("the fold is computed once, from the union", () => {
  // Nine groups against a seven-colour palette. Present on one day only in
  // two places, so a fold computed per-day would produce different sets.
  const NINE = ["a", "b", "c", "d", "e", "f", "g", "h", "i"];
  const A = { a: 90, b: 80, c: 70, d: 60, e: 50, f: 40, g: 30, h: 20 };
  const B = { a: 95, b: 85, c: 75, d: 65, e: 55, f: 45, g: 35, i: 5 };

  it("produces exactly one folded row", () => {
    const rows = build(NINE, A, B);
    const folded = rows.filter((r) => r.color === REST);

    expect(folded).toHaveLength(1);
  });

  it("sums each side over the same set of groups", () => {
    const rows = build(NINE, A, B);
    const folded = rows.find((r) => r.color === REST);

    // h and i are folded on BOTH sides, because the fold is decided from the
    // union. h is 20 on the left and absent on the right; i is absent on the
    // left and 5 on the right.
    expect(folded?.a).toBe(20);
    expect(folded?.b).toBe(5);
  });

  it("calls the folded row by how many groups it stands for", () => {
    const rows = build(NINE, A, B);

    expect(rows.find((r) => r.color === REST)?.label).toBe("其他 2 个");
  });

  it("gives a folded side null when none of its groups are there", () => {
    const rows = build(NINE, { a: 90, b: 80, c: 70, d: 60, e: 50, f: 40, g: 30 }, B);
    const folded = rows.find((r) => r.color === REST);

    expect(folded?.a).toBeNull();
    expect(folded?.b).toBe(5);
  });
});

describe("shares and the difference come off the same rows", () => {
  it("gives each side its share of that side's total", () => {
    const rows = build(["broad", "china"], { broad: 300, china: 100 },
                       { broad: 500, china: 100 });

    const broad = rows.find((r) => r.key === "broad");
    expect(broad?.shareA).toBeCloseTo(75, 6);
    expect(broad?.shareB).toBeCloseTo(83.3333, 3);
  });

  it("gives the difference in points", () => {
    const rows = build(["broad", "china"], { broad: 300, china: 100 },
                       { broad: 500, china: 100 });

    expect(rows.find((r) => r.key === "china")?.delta).toBeCloseTo(16.6667 - 25, 3);
  });

  it("has no difference when one side is absent", () => {
    // Going from "not in the portfolio" to 18% is not "+18 points" -- the two
    // states are not on one scale.
    const rows = build(["broad", "lev"], { broad: 300 }, { broad: 500, lev: 60 });

    expect(rows.find((r) => r.key === "lev")?.delta).toBeNull();
  });

  it("gives a difference of zero when the two sides match", () => {
    // Distinct from absence: both sides are there and the difference really
    // is nothing. The table renders 0.0 here and a dash above.
    const rows = build(["broad", "china"], { broad: 300, china: 100 },
                       { broad: 600, china: 200 });

    expect(rows.find((r) => r.key === "broad")?.delta).toBeCloseTo(0, 9);
  });
});

describe("the totals come back with the rows", () => {
  it("gives each side its own total", () => {
    // The ring centres write these. Returned rather than re-derived by the
    // caller: a second place summing a day would trip the guard that says
    // only one place may.
    const got = result(["broad", "china"], { broad: 300, china: 100 }, { broad: 500 });

    expect(got.totalA).toBe(400);
    expect(got.totalB).toBe(500);
  });
});

describe("presence is a key check, not a value check", () => {
  it("keeps a group both days held at zero", () => {
    // The case that separates `group in a` from `a[group] > 0`. Zero on both
    // sides is still a row: the group was in the portfolio, worth nothing.
    // Without this input the two predicates agree everywhere -- a probe
    // swapping them left all fourteen tests green.
    const rows = build(["broad", "china"], { broad: 300, china: 0 }, { broad: 500, china: 0 });

    const china = rows.find((r) => r.key === "china");
    expect(china).toBeDefined();
    expect(china?.a).toBe(0);
    expect(china?.b).toBe(0);
    // Both sides present, so the difference is a number -- 0.0, not a dash.
    expect(china?.delta).toBeCloseTo(0, 9);
  });
});

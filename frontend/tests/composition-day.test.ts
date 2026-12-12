/**
 * One day's figures, and the guard that keeps them coming from one place.
 *
 * The obvious assertion -- ring segments sum to the stack's layers for the
 * same day -- cannot fail once both read the same `points[i].groups`. It is
 * a comparison of one number with itself, and a guard that cannot fail is
 * worse than none: it implies a protection that is not there.
 *
 * What can actually go wrong is a SECOND place learning to total a day.
 * That is a fact about the source, not about any render, so the guard reads
 * the source and counts.
 */

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { dayTotal } from "../app/composition/day";

const DIR = join(process.cwd(), "app", "composition");

describe("dayTotal", () => {
  it("adds up the groups present on the day", () => {
    expect(dayTotal({ broad: 100, china: 25.5 })).toBe(125.5);
  });

  it("is zero for a day with no groups", () => {
    // Reached on a day every holding was outside its priced span. Zero, not
    // NaN and not a throw: callers divide by it and guard the zero.
    expect(dayTotal({})).toBe(0);
  });
});

describe("only one place totals a day", () => {
  it("counts exactly one site across the composition page", () => {
    const sites = readdirSync(DIR)
      .filter((f) => f.endsWith(".ts") || f.endsWith(".tsx"))
      .flatMap((file) => {
        const src = readFileSync(join(DIR, file), "utf8");
        // The shape both sites used before they were merged: take the
        // values of a day's group map and fold them.
        const hits = src.match(/Object\.values\([^)]*\)[\s\S]{0,40}?\.reduce\(/g);
        return (hits ?? []).map(() => file);
      });

    // Asserting the COUNT, not that the site lives in a known file. The
    // second form is blind to a newly added third site, which is the whole
    // thing being guarded against.
    expect(sites).toHaveLength(1);
    expect(sites[0]).toBe("day.ts");
  });
});

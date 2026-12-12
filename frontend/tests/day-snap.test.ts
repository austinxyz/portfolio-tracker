/**
 * The snapping rule, shared by the composition page and the trend page.
 *
 * The rule is "the last point at or before the date asked for"; the
 * DEFAULT is not part of it. Composition shows the window's first point so
 * it has something to compare the latest one against; trend shows nothing
 * at all until a point is picked. Moving the default along with the rule
 * would silently change one page.
 *
 * The count guard exists because this repository has shipped one predicate
 * with two implementations before: `shares_held_at` had two, both green,
 * and they disagreed about the same lot.
 */

import { readFileSync, readdirSync } from "node:fs";
import { join, sep } from "node:path";
import { describe, expect, it } from "vitest";

import { snapDay } from "../lib/day-snap";

const ROOTS = ["app", "lib"];

/** A backward scan compares a day in the series against the day asked for.
 *  Matched on the OPERANDS rather than on any one spelling of the loop, so
 *  a second implementation written differently still counts.
 *
 *  BOTH operator directions. `days[i] <= wanted` and `wanted >= days[i]`
 *  are the same comparison, and a guard that only knows one of them lets
 *  the other coexist while reading as though it covered the rule. */
//
//  BOTH operands must look like a date. Requiring it only of one side
//  matched `dayChange >= 0` in five unrelated files -- a number against a
//  literal, which is not this rule at all. The scan compares a day in the
//  series against the day asked for, so both ends are day-shaped.
const DAYISH = String.raw`[\w.$[\]]*(?:day|date|wanted|asked|selected|iso|target)[\w.$[\]]*`;
const SCAN = new RegExp(String.raw`${DAYISH}\s*[<>]=\s*${DAYISH}`, "i");

function scanSites(): string[] {
  const found: string[] = [];
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(path);
      } else if (/\.tsx?$/.test(entry.name)) {
        // One entry per FILE, not per match. A single implementation with
        // two matching lines in it is still one site, and counting matches
        // would make the guard fail for a reason it does not name.
        if (SCAN.test(readFileSync(path, "utf8"))) {
          found.push(path.split(sep).join("/"));
        }

      }
    }
  };
  for (const root of ROOTS) walk(join(process.cwd(), root));
  return found;
}

describe("snapDay", () => {
  const days = ["2026-01-02", "2026-01-05", "2026-01-06"];

  it("takes the last point at or before the day asked for", () => {
    // 01-03 and 01-04 are not in the series; the answer is 01-02, and the
    // caller is told the day it asked for was not the day it got.
    expect(snapDay(days, "2026-01-04", 0)).toEqual({
      index: 0,
      day: "2026-01-02",
      asked: "2026-01-04",
    });
  });

  it("reports an exact hit as no snap at all", () => {
    expect(snapDay(days, "2026-01-05", 0)).toEqual({
      index: 1,
      day: "2026-01-05",
      asked: null,
    });
  });

  it("still reports a snap when the day is before every point", () => {
    // Lands on the default index, but the caller DID ask for a date and is
    // not being shown it -- which is what the disclosure says. Only an
    // unreadable value counts as no choice at all.
    expect(snapDay(days, "2025-12-31", 0)).toEqual({
      index: 0,
      day: "2026-01-02",
      asked: "2025-12-31",
    });
  });

  it("takes the default index the caller passes, not one of its own", () => {
    // The two pages differ here and only here. Passing 2 must land on the
    // last point, which is what composition would NOT do.
    expect(snapDay(days, null, 2)).toEqual({
      index: 2,
      day: "2026-01-06",
      asked: null,
    });
  });

  it("treats an unreadable date as no choice rather than a snap", () => {
    // `2026-99-99` sorts fine and does not exist. Reporting it as `asked`
    // would put "no quotes for 2026-99-99, showing ..." on the page,
    // describing a snap that never happened.
    expect(snapDay(days, "2026-99-99", 0)).toEqual({
      index: 0,
      day: "2026-01-02",
      asked: null,
    });
  });

  it("has nothing to resolve in an empty series", () => {
    expect(snapDay([], "2026-01-04", 0)).toBe(null);
  });
});

describe("only one place implements the snapping rule", () => {
  it("counts exactly one site across app/ and lib/", () => {
    const sites = scanSites();

    // The COUNT, not the location. Asserting "it lives in day-snap.ts" is
    // blind to a second implementation appearing next to it, which is the
    // whole thing being guarded against.
    expect(sites).toHaveLength(1);
    expect(sites[0]).toMatch(/lib\/day-snap\.ts$/);
  });
});

/**
 * The trend page's selected day: the key that carries it, the URL that
 * builds it, and what "nothing selected" means here.
 *
 * A separate key from `slice`. This console has shipped one key serving
 * two purposes before -- on /positions the `account` key drove both the
 * filter bar and the selected row, so opening a holding also filtered the
 * table beneath it. Both halves had passing tests; only a click in a real
 * browser showed it.
 */

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { DAY_KEY, readTrend, selectedPoint, trendHref } from "../app/trend/query";
import { SLICE_KEY } from "../app/trend/slice";

const DAYS = ["2026-01-02", "2026-03-10", "2026-06-12"];

describe("the selected day travels in its own key", () => {
  it("is not the slice key", () => {
    // Asserted rather than assumed. The two are read by different things
    // and a shared name is exactly the defect being avoided.
    expect(DAY_KEY).not.toBe(SLICE_KEY);
  });

  it("reads the day and the slice independently", () => {
    expect(readTrend({ [SLICE_KEY]: "acct:Chase", [DAY_KEY]: "2026-06-12" })).toEqual({
      slice: "acct:Chase",
      day: "2026-06-12",
    });
  });

  it("reports no day when the key is absent", () => {
    expect(readTrend({ [SLICE_KEY]: "acct:Chase" }).day).toBe(null);
  });
});

describe("choosing a day keeps the slice, and vice versa", () => {
  it("carries the slice through when the day changes", () => {
    const url = new URL(
      trendHref({ slice: "acct:Chase", day: null }, { day: "2026-06-12" }),
      "http://x",
    );

    expect(url.searchParams.get(SLICE_KEY)).toBe("acct:Chase");
    expect(url.searchParams.get(DAY_KEY)).toBe("2026-06-12");
  });

  it("carries the day through when the slice changes", () => {
    const url = new URL(
      trendHref({ slice: "all", day: "2026-06-12" }, { slice: "bucket:china" }),
      "http://x",
    );

    expect(url.searchParams.get(SLICE_KEY)).toBe("bucket:china");
    expect(url.searchParams.get(DAY_KEY)).toBe("2026-06-12");
  });

  it("omits the day rather than writing an empty one", () => {
    // `day=` is still a value. It would make "nothing chosen" and "a value
    // that failed to parse" indistinguishable, and the page answers those
    // two differently.
    const href = trendHref({ slice: "all", day: null }, {});

    expect(href).not.toContain(`${DAY_KEY}=`);
  });

  it("omits the slice when it is the default", () => {
    expect(trendHref({ slice: "all", day: null }, {})).toBe("/trend");
  });
});

describe("selectedPoint", () => {
  it("selects nothing when no day was asked for", () => {
    // The composition page defaults to the window's first point because it
    // draws two rings side by side. This page draws one line and defaults
    // to no selection at all -- which is why the default is the caller's
    // and not part of the shared rule.
    expect(selectedPoint(DAYS, null)).toBe(null);
  });

  it("snaps to the last point at or before the day asked for", () => {
    expect(selectedPoint(DAYS, "2026-06-11")).toEqual({
      index: 1,
      day: "2026-03-10",
      asked: "2026-06-11",
    });
  });

  it("selects an exact day without claiming a snap", () => {
    expect(selectedPoint(DAYS, "2026-03-10")).toEqual({
      index: 1,
      day: "2026-03-10",
      asked: null,
    });
  });

  it("selects nothing when the series is empty", () => {
    expect(selectedPoint([], "2026-03-10")).toBe(null);
  });
});

describe("only one place builds a trend URL", () => {
  it("counts exactly one site across the trend page", () => {
    const dir = join(process.cwd(), "app", "trend");
    const sites = readdirSync(dir)
      .filter((f) => /\.tsx?$/.test(f))
      .filter((file) => {
        const src = readFileSync(join(dir, file), "utf8")
          // Comments first. A comment explaining the rule names the very
          // thing the rule forbids, and counting it makes the guard fail
          // for a reason it does not name.
          .replace(/\/\*[\s\S]*?\*\//g, "")
          .replace(/^\s*\/\/.*$/gm, "");
        return /["'`]\/trend|URLSearchParams/.test(src);
      })
      .map((file) => ["app", "trend", file].join("/"));

    // The COUNT, not the location. Naming the known file is blind to a
    // second exit appearing beside it -- which is how the trades page grew
    // a third URL builder that silently dropped the bucket filter.
    expect(sites).toHaveLength(1);
    expect(sites[0]).toBe("app/trend/query.ts");
  });
});

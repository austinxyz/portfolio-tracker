/**
 * The two switches on the composition page, and the one place that builds
 * its URL.
 *
 * Two DIFFERENT keys, because this repository has already shipped a page
 * where one query key was consumed by two things: opening a position on
 * /positions also filtered the table to that position's account. And the
 * builder is counted rather than located, because the trades page grew a
 * third URL-building site (a GET form) that nobody counted, and changing a
 * date there silently cleared the bucket filter.
 */

import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { compositionHref, readComposition, resolveDay } from "@/app/composition/query";

describe("the two switches are independent", () => {
  it("keeps the dimension when only the axis changes", () => {
    const href = compositionHref({ dim: "account", axis: "share", day: null }, { axis: "abs" });

    const url = new URL(href, "http://x");
    expect(url.searchParams.get("dim")).toBe("account");
    expect(url.searchParams.get("axis")).toBe("abs");
  });

  it("keeps the axis when only the dimension changes", () => {
    const href = compositionHref({ dim: "bucket", axis: "abs", day: null }, { dim: "account" });

    const url = new URL(href, "http://x");
    expect(url.searchParams.get("dim")).toBe("account");
    expect(url.searchParams.get("axis")).toBe("abs");
  });

  it("falls back to the default cut for a stale bookmark", () => {
    // A URL nobody can edit is answered with the default view, not an
    // error page -- same reasoning as the trend page's slice parsing.
    expect(readComposition({ dim: "nonsense", axis: "sideways" })).toEqual({
      dim: "bucket",
      axis: "share",
      day: null,
    });
  });

  it("reads both switches out of the query", () => {
    expect(readComposition({ dim: "account", axis: "abs" })).toEqual({
      dim: "account",
      axis: "abs",
      day: null,
    });
  });
});

describe("only one place builds the URL", () => {
  it("has exactly one site constructing a /composition URL", () => {
    // COUNTS the sites. Asserting a known path instead would pass a second
    // site into existence unnoticed while failing on an innocent move.
    const root = join(process.cwd(), "app");

    const walk = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
        e.isDirectory()
          ? walk(join(dir, e.name))
          : e.name.endsWith(".tsx") || e.name.endsWith(".ts")
            ? [join(dir, e.name)]
            : [],
      );

    // Comments stripped first, so the explanation above a builder does not
    // read as a builder. The bare path rather than a quoted one, so
    // interpolated construction counts too.
    const strip = (src: string) =>
      src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");

    const sites = walk(root).filter((file) =>
      strip(readFileSync(file, "utf8")).includes("/composition"),
    );

    // Separator-normalised: a hardcoded "\\" fails on any CI that is not
    // Windows.
    const normalised = sites.map((s) => s.replaceAll("\\", "/"));
    expect(normalised.filter((s) => !s.endsWith("app/ConsoleShell.tsx"))).toHaveLength(1);
    expect(normalised.join()).toContain("app/composition/query.ts");
  });
});

describe("the selected day", () => {
  it("is absent from the view when the URL does not carry one", () => {
    expect(readComposition({}).day).toBeNull();
  });

  it("is carried through as written, unvalidated", () => {
    // Parsed against the SERIES, not here: which days exist is a fact about
    // the fetched data, and this function runs before the fetch.
    expect(readComposition({ day: "2026-06-12" }).day).toBe("2026-06-12");
  });

  it("survives a change of dimension", () => {
    const href = compositionHref(
      { dim: "bucket", axis: "share", day: "2026-06-12" },
      { dim: "account" },
    );
    const url = new URL(href, "http://x");
    expect(url.searchParams.get("day")).toBe("2026-06-12");
    expect(url.searchParams.get("dim")).toBe("account");
  });

  it("is left out of the URL entirely when there is none", () => {
    // Not `day=`. An empty value is a value, and it would make "no day
    // chosen" and "a day that failed to parse" the same string.
    const href = compositionHref({ dim: "bucket", axis: "share", day: null }, {});
    expect(new URL(href, "http://x").searchParams.has("day")).toBe(false);
  });
});

describe("resolveDay", () => {
  // Weekdays only, with the weekend between the 12th and the 15th missing,
  // which is where the snapping rule earns its keep.
  const DAYS = ["2026-06-10", "2026-06-11", "2026-06-12", "2026-06-15"];

  it("shows the FIRST day when none was asked for", () => {
    // Changed with composition-day-compare. The page now draws the selected
    // day beside the latest one, so defaulting to the last point would put
    // the same day on both sides and fill the difference column with zeros.
    // The first point makes the default "year start versus latest", which is
    // how the rest of this console frames a year.
    const got = resolveDay(DAYS, null);
    expect(got?.day).toBe("2026-06-10");
    // Not a snap: nobody asked for anything, so there is nothing to explain.
    expect(got?.asked).toBeNull();
  });

  it("still falls back to the FIRST day on an unreadable date", () => {
    // The unreadable case routes through the same branch as "nothing asked
    // for", so it moves with it. Its silence is unchanged: describing a snap
    // that did not happen would still be a lie.
    const got = resolveDay(DAYS, "not-a-date");
    expect(got?.day).toBe("2026-06-10");
    expect(got?.asked).toBeNull();
  });

  it("shows the day asked for when it exists", () => {
    const got = resolveDay(DAYS, "2026-06-11");
    expect(got?.day).toBe("2026-06-11");
    expect(got?.asked).toBeNull();
  });

  it("shows the last day at or before a weekend, and says it moved", () => {
    const got = resolveDay(DAYS, "2026-06-14");
    expect(got?.day).toBe("2026-06-12");
    expect(got?.asked).toBe("2026-06-14");
  });

  it("shows the first day when the date is before the window", () => {
    // The one branch a rule phrased as "step backwards" gets wrong: there
    // is nothing behind the first day to step to.
    const got = resolveDay(DAYS, "2026-01-01");
    expect(got?.day).toBe("2026-06-10");
    expect(got?.asked).toBe("2026-01-01");
  });

  it("shows the last day when the date is after the window", () => {
    const got = resolveDay(DAYS, "2026-12-31");
    expect(got?.day).toBe("2026-06-15");
    expect(got?.asked).toBe("2026-12-31");
  });

  it("gives the index into the series, not just the date", () => {
    // The marker on the stacked chart needs the position, and deriving it a
    // second time from the date is how two places end up disagreeing.
    expect(resolveDay(DAYS, "2026-06-11")?.index).toBe(1);
  });

  it("has no answer when the series is empty", () => {
    expect(resolveDay([], "2026-06-11")).toBeNull();
  });
});

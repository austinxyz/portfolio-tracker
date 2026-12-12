/**
 * The way into the single-ticker page, and the way back out.
 *
 * The link has to carry the positions page's current filters, and the code
 * that builds it has to live in exactly one place. Both halves are learned
 * requirements: the trades page grew a third URL-building site (a GET form)
 * that nobody counted, and changing a date there silently cleared the
 * bucket filter.
 */

import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { tickerHref } from "@/app/positions/query";

describe("the link into a ticker", () => {
  it("carries the filters that were applied", () => {
    const href = tickerHref(
      { account: "Roth IRA", q: "nv", guard: "flagged", bucket: "china" },
      "NVDA",
    );

    const url = new URL(href, "http://x");
    expect(url.pathname).toBe("/ticker/NVDA");
    expect(url.searchParams.get("acct")).toBe("Roth IRA");
    expect(url.searchParams.get("q")).toBe("nv");
    expect(url.searchParams.get("guard")).toBe("flagged");
    expect(url.searchParams.get("bucket")).toBe("china");
  });

  it("changes when the filters change", () => {
    // Two different filter sets, or the case above would hold for an
    // implementation that hardcoded one.
    const a = tickerHref({ account: "Chase" }, "NVDA");
    const b = tickerHref({ account: "Roth IRA" }, "NVDA");

    expect(a).not.toBe(b);
    expect(new URL(a, "http://x").searchParams.get("acct")).toBe("Chase");
    expect(new URL(b, "http://x").searchParams.get("acct")).toBe("Roth IRA");
  });

  it("carries nothing when nothing was filtered", () => {
    expect(tickerHref({}, "NVDA")).toBe("/ticker/NVDA");
  });

  it("escapes a ticker that would otherwise change the path", () => {
    const href = tickerHref({}, "BRK.B");
    expect(new URL(href, "http://x").pathname).toBe("/ticker/BRK.B");
  });
});

describe("only one place builds it", () => {
  it("has exactly one site constructing a /ticker/ URL", () => {
    // COUNTS the sites. Asserting the known path instead would pass a
    // second site into existence unnoticed while failing on an innocent
    // move of the builder -- and the failure this guards against is
    // precisely a site nobody counted: the trades page grew a GET form
    // that rewrote the query string from its own fields and silently
    // dropped a filter.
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
    // read as a builder. Searching the bare path rather than a quoted one
    // catches interpolated construction too -- `${base}/ticker/${t}` has no
    // quote in front of it.
    const strip = (src: string) =>
      src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");

    const sites = walk(root).filter((file) =>
      strip(readFileSync(file, "utf8")).includes("/ticker/"),
    );

    expect(sites).toHaveLength(1);
    // Separator-normalised: `join` yields "\\" on Windows and "/" elsewhere,
    // and a hardcoded separator fails on any CI runner that is not Windows.
    expect(sites[0].replaceAll("\\", "/")).toContain("app/positions/query.ts");
  });
});

describe("the panel itself", () => {
  it("links out and draws no chart of its own", () => {
    // A static assertion, and it is the only form that reaches this: a
    // chart added to the panel would render perfectly well and turn
    // nothing red. What it would cost is the thing the separate page
    // exists for -- 340px cannot separate 30 fills.
    const src = readFileSync(
      join(process.cwd(), "app", "positions", "PositionDetail.tsx"),
      "utf8",
    );

    expect(src).toContain("tickerHref");
    expect(src).not.toMatch(/<svg|TickerView|polyline/);
  });
});

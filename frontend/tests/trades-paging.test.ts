/**
 * The trades page's paging vocabulary: `page` and `per` in the URL.
 *
 * Everything here is pure: reading the URL, deciding what it legitimately
 * asked for, and building the links back out. The slicing itself lives with
 * the page (and must run last, after the bucket filter) — that is a
 * different group's problem.
 *
 * The load-bearing cases are the ones about what is DROPPED. This page
 * already refuses to send the backend a condition it knows is malformed,
 * because a 400 inside a Server Component takes the whole page to
 * error.tsx; paging joins that rule rather than inventing a second one.
 */

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";

import { readTradeQuery, tradeRequest, tradeHref, PER_PAGE_OPTIONS } from "@/app/trades/query";

describe("reading page and per off the URL", () => {
  it("defaults to the first page at the smallest size", () => {
    const { query } = readTradeQuery({});

    expect(query.page).toBe(1);
    expect(query.per).toBe(50);
  });

  it("takes the values the URL asked for", () => {
    const { query } = readTradeQuery({ page: "3", per: "100" });

    expect(query.page).toBe(3);
    expect(query.per).toBe(100);
  });

  it("offers exactly three sizes, and no 'everything' option", () => {
    // "All" is the path paging exists to replace. Putting it on screen
    // makes the slow path one click away and permanent.
    expect(PER_PAGE_OPTIONS).toEqual([50, 100, 200]);
  });
});

describe("a page size the console does not offer is a dropped condition", () => {
  it("falls back to the default and says so", () => {
    // Asserted on the VALUE, not only on the message. An implementation
    // that prints a warning and then honours per=9999 satisfies a
    // message-only assertion while serving 9999 rows in one page — which
    // is the exact thing paging was added to stop.
    const { query, problem, dropped } = readTradeQuery({ per: "9999" });

    expect(query.per).toBe(50);
    expect(dropped.per).toBe(true);
    expect(problem).toContain("每页");
  });

  it("treats a non-numeric size the same way", () => {
    const { query, dropped } = readTradeQuery({ per: "abc" });

    expect(query.per).toBe(50);
    expect(dropped.per).toBe(true);
  });

  it("leaves a legitimate size alone, and says nothing", () => {
    // The other branch: dropping every size would satisfy the two cases
    // above while making the control useless.
    const { query, problem, dropped } = readTradeQuery({ per: "200" });

    expect(query.per).toBe(200);
    expect(dropped.per).toBeUndefined();
    expect(problem).toBeNull();
  });
});

describe("a page number that cannot exist is a dropped condition too", () => {
  it.each([
    ["not a number", "abc"],
    ["zero", "0"],
    ["negative", "-1"],
  ])("falls back to the first page: %s", (_label, value) => {
    const { query, dropped } = readTradeQuery({ page: value });

    expect(query.page).toBe(1);
    expect(dropped.page).toBe(true);
  });

  it("leaves a legitimate page alone, and says nothing", () => {
    const { query, problem, dropped } = readTradeQuery({ page: "3" });

    expect(query.page).toBe(3);
    expect(dropped.page).toBeUndefined();
    expect(problem).toBeNull();
  });
});

describe("the paging keys never reach the backend", () => {
  it("keeps page, per and bucket out of the request", () => {
    // The backend knows nothing about these three. Sending one is a 400,
    // and a 400 raised inside a Server Component is the error page — so
    // this is not tidiness, it is the difference between a filter and a
    // white screen.
    const request = tradeRequest({
      action: "buy",
      acct: "Chase",
      page: 3,
      per: 200,
      bucket: "broad",
    });

    expect(request).toEqual({ action: "buy", account: "Chase" });
  });
});

describe("no filter link carries the page it was clicked from", () => {
  it("drops page while carrying everything else through", () => {
    // Without this, narrowing the result set from page 7 lands on an empty
    // table — and an empty table reads as "nothing matched this filter",
    // not as "you are past the end".
    const href = tradeHref(
      { action: "buy", acct: "Chase", from: "2026-01-01", page: 7, per: 100 },
      { action: "sell" },
    );
    const params = new URL(href, "http://x").searchParams;

    expect(params.has("page")).toBe(false);
    expect(params.get("action")).toBe("sell");
    expect(params.get("acct")).toBe("Chase");
    expect(params.get("from")).toBe("2026-01-01");
    // `per` is a preference, not a position: keeping it means the reader
    // does not have to re-pick 200 rows every time they touch a filter.
    expect(params.get("per")).toBe("100");
  });
});

describe("the date form is the THIRD exit, and it was missed", () => {
  // I counted two places that build filter URLs — tradeHref and
  // AccountSegment's carry — and there are three. The date range is a GET
  // form, so submitting it rewrites the whole query string from its own
  // fields: anything without a hidden input is silently dropped. Changing a
  // date while a bucket is selected cleared the bucket, and the two tests
  // below this one both stayed green.
  const source = () =>
    readFileSync(
      path.join(process.cwd(), "app/trades/TradeFilters.tsx"),
      "utf-8",
    );

  const carriedFields = () => {
    // The fields live in ONE component now, used by every form on the bar.
    // Asserting them inside each <form> would go back to counting exits by
    // hand, which is what missed this one.
    const src = source();
    const start = src.indexOf("function CarriedFields");
    return src.slice(start, src.indexOf(String.fromCharCode(10) + "}", start));
  };

  it("carries every other condition as a hidden field", () => {
    for (const name of ["action", "acct", "ticker", "bucket", "per"]) {
      expect(carriedFields()).toContain(`name="${name}"`);
    }
  });

  it("does not carry the page", () => {
    expect(carriedFields()).not.toContain('name="page"');
  });

  it("is used by every form on the bar, not copied into one of them", () => {
    const src = source();
    const forms = src.match(/<form/g)?.length ?? 0;
    const uses = src.match(/<CarriedFields/g)?.length ?? 0;

    expect(forms).toBeGreaterThan(1);
    expect(uses).toBe(forms);
  });
});

describe("the account segment is the second exit, and it obeys the same rule", () => {
  // A separate case on purpose. `tradeHref` builds the chips and the pager;
  // `AccountSegment` builds its own hrefs from a `carry` object, and a test
  // that only covers tradeHref would pass while switching account silently
  // dropped the bucket filter — two correct parts, wrong wiring.
  const source = () =>
    readFileSync(
      path.join(process.cwd(), "app/trades/TradeFilters.tsx"),
      "utf-8",
    );

  const carry = () => {
    const src = source();
    const start = src.indexOf("carry={{");
    return src.slice(start, src.indexOf("}}", start));
  };

  it("carries the bucket and the page size through an account switch", () => {
    expect(carry()).toContain("bucket");
    expect(carry()).toContain("per");
  });

  it("never carries the page", () => {
    expect(carry()).not.toContain("page");
  });
});

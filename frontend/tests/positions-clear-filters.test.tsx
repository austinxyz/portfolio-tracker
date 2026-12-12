/**
 * The filter bar's "clear everything" link.
 *
 * These used to live beside the bucket chip's own tests. The chip is gone
 * -- the segment shows which bucket is on, and one state in two places is
 * noise -- but what these assert was never about the chip.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { Filters } from "@/app/positions/Filters";

afterEach(cleanup);

const ACCOUNTS = ["Chase 个人应税账户", "Roth IRA"];
const COUNTS = { "Chase 个人应税账户": 5, "Roth IRA": 3 };

function renderFilters(params: Record<string, string>, shown = 4, total = 33) {
  return render(
    <Filters
      params={params}
      accounts={ACCOUNTS}
      counts={COUNTS}
      buckets={["broad", "china"]}
      bucketCounts={{ broad: 6, china: 4 }}
      unclassified={0}
      shown={shown}
      total={total}
    />,
  );
}

describe("clearing everything", () => {
  it("offers 清除筛选 when only a bucket is filtered, and it drops the bucket", () => {
    renderFilters({ bucket: "china" });

    const clear = screen.getByRole("link", { name: "清除筛选" });
    expect(clear.getAttribute("href")).toBe("/positions");
  });

  it("does not offer it when nothing is filtered", () => {
    renderFilters({}, 33, 33);

    expect(screen.queryByRole("link", { name: "清除筛选" })).toBeNull();
  });
});

describe("the bucket picker is wired into the bar", () => {
  // The segment has its own tests; what those cannot see is whether the
  // page-level component hands it anything at all.
  it("renders the buckets it was given", () => {
    renderFilters({ bucket: "china" });

    expect(screen.getByRole("link", { name: /中国/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /宽基/ })).toBeInTheDocument();
  });

  it("carries the account, search and guard filters onto the bucket links", () => {
    renderFilters({ account: "Roth IRA", q: "kw", guard: "flagged" });

    const u = new URL(
      screen.getByRole("link", { name: /中国/ }).getAttribute("href")!,
      "http://x",
    );
    expect(u.searchParams.get("bucket")).toBe("china");
    expect(u.searchParams.get("acct")).toBe("Roth IRA");
    expect(u.searchParams.get("q")).toBe("kw");
    expect(u.searchParams.get("guard")).toBe("flagged");
  });
});

/**
 * The trend view.
 *
 * Three disclosures carry more weight here than the chart does, because
 * each of them names something the numbers cannot show on their own:
 *
 *   - holdings left out for want of a price. Excluding them and counting
 *     them as zero draw an IDENTICAL curve, so the count is the only place
 *     the difference is observable at all.
 *   - the dividend gap, which has a SIGN. Saying "excludes dividends"
 *     without saying which way it pushes leaves the reader unable to work
 *     out whether the excess is flattered or understated.
 *   - a bucket's retroactivity, which applies to bucket slices and not to
 *     account ones.
 *
 * Each has its negative branch tested too. A disclosure that renders
 * unconditionally reads as a standing instruction, and this repository has
 * shipped exactly that before -- a "0 unclassified" line that appeared
 * every time the page was opened.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { TrendView } from "@/app/trend/TrendView";
import type { Trend } from "@/lib/api";

afterEach(cleanup);

function trend(over: Partial<Trend> = {}): Trend {
  return {
    start: "2026-01-02",
    end: "2026-08-14",
    points: [
      {
        day: "2026-01-02",
        portfolio: 0,
        benchmarks: { SPY: 0, QQQ: 0 },
        break_before: false, value: 0, segment: null, outside_segment: null
      },
      {
        day: "2026-08-14",
        portfolio: 14.2,
        benchmarks: { SPY: 11.0, QQQ: 16.8 },
        break_before: false, value: 0, segment: null, outside_segment: null
      },
    ],
    portfolio_return: 14.2,
    benchmark_returns: { SPY: 11.0, QQQ: 16.8 },
    excess_pp: { SPY: 3.2, QQQ: -2.6 },
    benchmarks: ["SPY", "QQQ"],
    unavailable_benchmarks: [],
    excluded_positions: 0,
    excluded_value: 0,
    skipped_days: 0,
    missing_benchmark_days: { SPY: 0, QQQ: 0 },
    ...over,
  };
}

const ACCOUNTS = ["Chase 个人应税账户", "Roth IRA"];
const BUCKETS = [{ slug: "china", label: "中国" }];

function view(over: Partial<Trend> = {}, slice = "all") {
  return render(
    <TrendView
      trend={trend(over)}
      query={{ slice: slice, day: null }}
      accounts={ACCOUNTS}
      buckets={BUCKETS}
    />,
  );
}

describe("the headline", () => {
  it("gives all three figures and both trading days", () => {
    const { container } = view();

    expect(container.textContent).toContain("+14.2%");
    expect(container.textContent).toContain("+11.0%");
    expect(container.textContent).toContain("+3.2 pp");
    expect(container.textContent).toContain("2026-01-02");
    expect(container.textContent).toContain("2026-08-14");
  });

  it("names the benchmark rather than calling it 'benchmark'", () => {
    expect(view().container.textContent).toContain("SPY");
  });

  it("shows a negative excess as negative", () => {
    // Sign, on the figure whose sign is the entire point.
    const { container } = view({
      portfolio_return: -6.4,
      benchmark_returns: { SPY: 11.0, QQQ: 16.8 },
      excess_pp: { SPY: -17.4, QQQ: -23.2 },
    });

    expect(container.textContent).toContain("−6.4%");
    expect(container.textContent).toContain("−17.4 pp");
  });
});

describe("positions left out", () => {
  /**
   * Scoped to the sentence's own element, not to the page's textContent.
   * Two of these assert what the wording must NOT say, and a page-wide
   * search would let any other sentence satisfy -- or defeat -- them. This
   * repository has shipped a row-wide `toContain` that its neighbour cell
   * was quietly satisfying.
   */
  const note = (over: Partial<Trend> = {}) =>
    view(over).container.querySelector("[data-excluded-note]");

  it("reports how many and how much", () => {
    const el = note({ excluded_positions: 2, excluded_value: 3210.4 });

    expect(el).not.toBeNull();
    expect(el!.textContent).toContain("2 个仓位全程没有报价被排除");
    expect(el!.textContent).toContain("$3,210.40");
  });

  it("says nothing when nothing was left out", () => {
    // The negative branch. Without it, an implementation that always
    // renders "0 个仓位..." passes, and this page has shipped exactly that
    // shape of standing instruction before.
    expect(note()).toBeNull();
  });

  it("does not call a closed position a holding, and names the basis", () => {
    const el = note({ excluded_positions: 2, excluded_value: 3210.4 });

    // Existence asserted FIRST. Without it the two checks below read a
    // null-coalesced empty string, and "an empty string contains no 持仓"
    // is a proposition that cannot fail.
    expect(el).not.toBeNull();
    const text = el!.textContent!;

    // 持仓 says "currently held", which is false for a position that was
    // cleared inside the window -- and those are now most of them.
    expect(text).not.toContain("持仓");
    // The amount is a claim; without its basis the reader cannot tell
    // which of several near-identical figures it is. On production data
    // the candidate bases sit within about 6% of each other.
    expect(text).toContain("期初市值 + 期内买入");
  });
});

describe("the dividend disclosure", () => {
  it("states the direction, not merely the omission", () => {
    // "Excludes dividends" alone is unusable: the reader cannot tell
    // whether the excess is flattered or understated. The holdings yield
    // more than the benchmark, so the figure is too LOW.
    const text = view().container.textContent!;

    expect(text).toContain("不含股息");
    expect(text).toContain("优于");
  });
});

describe("a bucket's retroactivity", () => {
  it("is stated when a bucket is selected", () => {
    const text = view({}, "bucket:china").container.textContent!;

    expect(text).toContain("当前分类");
    expect(text).toContain("历史");
  });

  it("is not stated for an account, whose history does not move", () => {
    // Both branches. A lot never changes account, so the warning would be
    // false here -- and a warning that is always on stops being read.
    expect(view({}, "acct:Roth IRA").container.textContent).not.toContain("当前分类");
  });

  it("is not stated for the whole portfolio", () => {
    expect(view().container.textContent).not.toContain("当前分类");
  });
});

describe("dropped days", () => {
  it("says how many were not drawn", () => {
    expect(view({ skipped_days: 4 }).container.textContent).toContain("4 个交易日");
  });

  it("says nothing when every day was drawn", () => {
    expect(view().container.textContent).not.toContain("交易日没有画出");
  });
});

describe("a missing benchmark", () => {
  it("says so instead of drawing a flat line", () => {
    const text = view({
      benchmarks: [],
      unavailable_benchmarks: ["SPY", "QQQ"],
      benchmark_returns: {},
      excess_pp: {},
    }).container.textContent!;

    expect(text).toContain("SPY");
    expect(text).toContain("没有报价");
  });
});

describe("the slice control", () => {
  it("offers the whole portfolio, every account and every bucket", () => {
    view();

    expect(screen.getByRole("link", { name: "全部" })).toBeInTheDocument();
    for (const name of ACCOUNTS) {
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "中国" })).toBeInTheDocument();
  });

  it("builds links on its own key and never on the other pages' keys", () => {
    view();
    const href = screen.getByRole("link", { name: "Roth IRA" }).getAttribute("href")!;
    const params = new URL(href, "http://x").searchParams;

    expect(params.get("slice")).toBe("acct:Roth IRA");
    // The collision this console has already shipped once.
    expect(params.has("account")).toBe(false);
    expect(params.has("acct")).toBe(false);
    expect(params.has("bucket")).toBe(false);
  });

  it("marks the selected one", () => {
    view({}, "bucket:china");

    expect(screen.getByRole("link", { name: "中国" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(screen.getByRole("link", { name: "全部" })).not.toHaveAttribute(
      "aria-current",
    );
  });
});

describe("two benchmarks in the headline", () => {
  it("gives five figures", () => {
    const text = view().container.textContent!;

    expect(text).toContain("+14.2%");   // portfolio
    expect(text).toContain("+11.0%");   // SPY
    expect(text).toContain("+16.8%");   // QQQ
    expect(text).toContain("+3.2 pp");  // vs SPY
    expect(text).toContain("−2.6 pp");  // vs QQQ
  });

  it("never writes a bare 超额", () => {
    // With two excess figures on screen at once, and this fixture has them
    // opposite in sign, "超额 +3.2 pp" has no single meaning. The most
    // expensive class of bug in this repository is one word carrying two
    // definitions, so the rule is page-wide rather than label-only: prose
    // that wants to talk about both says so without the naked noun.
    const text = view().container.textContent!;

    expect(text).toContain("超额 vs SPY");
    expect(text).toContain("超额 vs QQQ");

    const bare = [...text.matchAll(/超额/g)].filter(
      (m) => !/^超额 vs (SPY|QQQ)/.test(text.slice(m.index!)),
    );
    expect(bare.map((m) => text.slice(m.index!, m.index! + 14))).toEqual([]);
  });

  it("labels each excess with the benchmark it is against", () => {
    // Both, and adjacent. A single labelled one would satisfy an
    // implementation that names the first and leaves the second bare.
    const text = view().container.textContent!;

    expect(text.indexOf("超额 vs SPY")).toBeGreaterThan(-1);
    expect(text.indexOf("超额 vs QQQ")).toBeGreaterThan(text.indexOf("超额 vs SPY"));
  });
});

describe("one benchmark absent for the whole window", () => {
  const absent = {
    benchmarks: ["SPY"],
    unavailable_benchmarks: ["QQQ"],
    benchmark_returns: { SPY: 11.0 },
    excess_pp: { SPY: 3.2 },
  };

  it("names the one that is missing", () => {
    const text = view(absent).container.textContent!;

    expect(text).toContain("QQQ");
    expect(text).toContain("没有报价");
  });

  it("still shows the other one's figures", () => {
    // The degradation is "one comparison line fewer", not "no comparison".
    const text = view(absent).container.textContent!;

    expect(text).toContain("+11.0%");
    expect(text).toContain("超额 vs SPY");
  });

  it("shows no figure for the absent one", () => {
    // The dangerous shape is a 0.0% that reads as "QQQ was flat".
    const text = view(absent).container.textContent!;

    expect(text).not.toContain("超额 vs QQQ");
    expect(text).not.toContain("+16.8%");
  });
});

describe("which benchmark cost the days", () => {
  it("names the benchmark rather than only counting the days", () => {
    // A total alone leaves the owner with nothing to act on: they cannot
    // tell whose price to go and backfill.
    const text = view({
      skipped_days: 3,
      missing_benchmark_days: { SPY: 0, QQQ: 3 },
    }).container.textContent!;

    expect(text).toContain("3 个交易日");
    expect(text).toContain("QQQ");
    expect(text).toMatch(/QQQ[^。]*缺价|缺价[^。]*QQQ/);
  });

  it("says nothing about a benchmark that cost no days", () => {
    // The negative branch. Without it, an implementation that always
    // prints "SPY 缺价 0 天" passes -- and this repository has shipped a
    // warning sentence that was true in only half its value range.
    const text = view({
      skipped_days: 3,
      missing_benchmark_days: { SPY: 0, QQQ: 3 },
    }).container.textContent!;

    expect(text).not.toMatch(/SPY[^。]*缺价/);
  });

  it("attributes nothing when the days were lost to an empty basket", () => {
    // Days can be skipped with both benchmarks perfectly priced. Blaming
    // one would send the reader after a price that is already there.
    const text = view({
      skipped_days: 2,
      missing_benchmark_days: { SPY: 0, QQQ: 0 },
    }).container.textContent!;

    expect(text).toContain("2 个交易日");
    expect(text).not.toContain("缺价");
  });

  it("reports the two counts as separate figures, not as a breakdown", () => {
    // One day missing both benchmarks is charged to EACH, so these total 2
    // against 1 skipped day. Rendered as a breakdown that reads
    // "1 day not drawn, OF WHICH SPY 1 day, OF WHICH QQQ 1 day", the page
    // contradicts itself in plain sight.
    //
    // The assertion is on the CONNECTOR, not merely on the numbers being
    // present. An earlier version of this test asserted only that both
    // names appeared, which passed against exactly the wording it was
    // named for rejecting.
    const text = view({
      skipped_days: 1,
      missing_benchmark_days: { SPY: 1, QQQ: 1 },
    }).container.textContent!;

    expect(text).toContain("1 个交易日");
    expect(text).toContain("SPY");
    expect(text).toContain("QQQ");
    // 其中 / 占 / 分别占 all assert a subset of the figure just stated.
    expect(text).not.toMatch(/其中|占[\s\S]{0,4}%|分别占/);
  });

  it("does not subordinate the attribution to the skipped total", () => {
    // The single-benchmark case, where a breakdown reading happens to be
    // arithmetically harmless and therefore easy to leave in.
    const text = view({
      skipped_days: 3,
      missing_benchmark_days: { SPY: 0, QQQ: 3 },
    }).container.textContent!;

    expect(text).not.toContain("其中");
  });
});

describe("the axis disclosure", () => {
  it("says the horizontal distance is not time", () => {
    // Adding month labels makes the axis LOOK like a time axis. It is not:
    // points are spaced one trading day apart regardless of how many
    // calendar days separate them, so a five-day gap occupies the same
    // width as a one-day one. Breaks are carried by the line breaking,
    // never by width.
    const text = view().container.textContent!;

    expect(text).toContain("交易日");
    expect(text).toMatch(/距离.*不代表|不代表.*时长/);
  });
});

/**
 * The positions table: columns, the unquoted row, sorting, filters, and the
 * two empty states.
 *
 * Sorting is pinned rather than left to the backend's order because a
 * VISUAL DIFF against an unordered table proves nothing — the rows would
 * differ between runs for reasons that have nothing to do with the change
 * under review.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, screen, cleanup, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import type { Position } from "@/lib/api";
import { PositionsTable } from "@/app/positions/PositionsTable";
import { GUARD_LABEL } from "@/app/guard";
import { applyFilters, sortPositions } from "@/app/positions/query";
import { QuoteStampLine } from "@/app/positions/QuoteStampLine";

afterEach(cleanup);

function position(over: Partial<Position> = {}): Position {
  return {
    ticker: "NVDA",
    account: "Roth IRA",
    current_shares: 40,
    avg_cost: 412.5,
    cost_basis: 16500,
    market_value: 28164,
    unrealized_pnl: 11664,
    unrealized_pnl_pct: 70.7,
    status: "active",
    price: 704.1,
    price_as_of: "2026-08-11",
    price_age_days: 0,
    bucket: null,
    stop: 620,
    target1: 880,
    target2: null,
    opening_date: null,
    prev_price: 702.29,
    prev_price_as_of: "2026-08-13",
    day_change: 72.4,
    day_change_pct: 2.62,
    ...over,
  };
}

const HEADERS = [
  "代码",
  "账户",
  "桶",
  "股数",
  "成本价",
  "现价",
  "当日",
  "市值",
  "未实现盈亏",
  "stop / T1 / T2",
];

describe("columns", () => {
  it("shows all ten, including 桶, 现价 and 当日", () => {
    // 现价 is the point: position-detail-fields shipped it three days ago
    // and nothing has ever displayed it.
    render(<PositionsTable positions={[position()]} />);
    const heads = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(HEADERS);
  });

  it("drops the two per-share columns, but never 当日, when the panel is open", () => {
    render(<PositionsTable positions={[position()]} narrow />);
    const heads = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["代码", "账户", "股数", "当日", "市值", "未实现盈亏", "stop / T1 / T2"]);
  });
});

describe("a position with no quote", () => {
  const unquoted = position({
    ticker: "ILLQD",
    price: null,
    market_value: null,
    unrealized_pnl: null,
    unrealized_pnl_pct: null,
    price_as_of: null,
    price_age_days: null,
    bucket: null,
    stop: 90,
    target1: 150,
  });

  it("shows an em dash for the three figures that depend on a price", () => {
    // Scoped to the price-dependent cells. Counting every dash in the row
    // made this test hostage to unrelated columns: 桶 renders one for an
    // unfiled ticker, and the count went to 4 without anything about
    // pricing having changed.
    render(<PositionsTable positions={[unquoted]} />);
    const row = screen.getByText("ILLQD").closest("tr")!;
    const dashes = within(row)
      .getAllByText("—")
      // ...and to the cells, not the levels. An unset target2 renders a
      // dash too, and it says nothing about pricing -- counting it would
      // make this test hostage to the stop/target column exactly as the
      // bucket column once made it hostage to classification.
      .filter(
        (el) =>
          el.closest("[data-col='bucket']") === null &&
          el.closest("[data-level]") === null,
      );
    expect(dashes).toHaveLength(3);
  });

  it("never shows zero in their place", () => {
    render(<PositionsTable positions={[unquoted]} />);
    const row = screen.getByText("ILLQD").closest("tr")!;
    // Zero is a number the owner could act on. The absence of a quote is
    // not, and the two must not look alike.
    expect(row.textContent).not.toMatch(/\$0\.00/);
  });

  it("still shows the stop and target, which the owner set themselves", () => {
    render(<PositionsTable positions={[unquoted]} />);
    const row = screen.getByText("ILLQD").closest("tr")!;
    expect(row).toHaveTextContent("90");
    expect(row).toHaveTextContent("150");
  });

  it("says 无报价 rather than guessing a guard", () => {
    render(<PositionsTable positions={[unquoted]} />);
    const row = screen.getByText("ILLQD").closest("tr")!;
    expect(row).toHaveTextContent("无报价");
  });
});

describe("guard, as the table shows it", () => {
  it("ignores target2 when deciding the guard, though the table shows it", () => {
    // This used to assert the whole rendering was byte-identical with and
    // without a second target. Half of that is still true and is the half
    // worth keeping: `guardOf` reads target1 only, because nothing orders
    // target1 against target2 and "approaching" would have no defined
    // meaning. The other half stopped being true when target2 joined the
    // column -- the live leg of a one-cancels-other pair IS target2, so a
    // page that hides it cannot say which leg is resting.
    const pill = (target2: number | null) => {
      const { container } = render(
        <PositionsTable positions={[position({ target2 })]} />,
      );
      const got = container.querySelector("[data-col='guard'] span")!.textContent;
      cleanup();
      return got;
    };

    expect(pill(1)).toBe(pill(null));
  });

  function pillFor(over: Partial<Position>): string | null {
    render(<PositionsTable positions={[position(over)]} />);
    const row = screen.getByText("NVDA").closest("tr")!;
    // Located by its own attribute rather than by index: 当日 was inserted
    // ahead of this column later, and a positional lookup would have
    // reported a guard failure when nothing about the guard had changed.
    const guard = row.querySelector("[data-col='guard']")!;
    return guard.textContent?.replace(/[\d./\s—]+$/, "") ?? null;
  }

  // The four positive states. Without these the suite only proves what the
  // guard does NOT say, which leaves every threshold free to be wrong in
  // the direction that still looks plausible.
  it("says 跌破 stop below the stop", () => {
    expect(pillFor({ price: 600, stop: 620, target1: 880 })).toBe("跌破 stop");
  });

  it("says 跌破 stop exactly at the stop, not one cent below", () => {
    // The comparison is <=. At the stop the instruction has been reached;
    // treating it as "approaching" would delay the alert by a tick.
    expect(pillFor({ price: 620, stop: 620, target1: 880 })).toBe("跌破 stop");
  });

  it("says 接近 stop inside the band above the stop", () => {
    expect(pillFor({ price: 650, stop: 620, target1: 880 })).toBe("接近 stop");
  });

  it("says 接近 stop exactly at the top of the band", () => {
    // 620 * 1.08 = 669.6, inclusive.
    expect(pillFor({ price: 669.6, stop: 620, target1: 880 })).toBe("接近 stop");
  });

  it("says 区间内 one cent above the band", () => {
    expect(pillFor({ price: 669.61, stop: 620, target1: 880 })).toBe("区间内");
  });

  it("says 接近 target exactly at the bottom of the target band", () => {
    // 880 * 0.92 = 809.6, inclusive.
    expect(pillFor({ price: 809.6, stop: 620, target1: 880 })).toBe("接近 target");
  });

  it("says 区间内 one cent below the target band", () => {
    expect(pillFor({ price: 809.59, stop: 620, target1: 880 })).toBe("区间内");
  });

  it("prefers 接近 target when a position is somehow near both", () => {
    // Bands overlap when stop and target sit close together. The order in
    // guardOf decides, and the good news wins -- worth pinning, because
    // reordering the branches would silently flip it.
    expect(pillFor({ price: 101, stop: 100, target1: 108 })).toBe("接近 target");
  });

  it("does not call a position with target1 = 0 'approaching'", () => {
    render(<PositionsTable positions={[position({ price: 24.1, stop: null, target1: 0 })]} />);
    expect(screen.queryByText("接近 target")).toBeNull();
  });

  it("does not call a position with stop = 0 'below stop'", () => {
    // A stop of 0 is a real instruction, distinct from unset -- but no
    // real price is <= 0, so it must never trigger.
    render(<PositionsTable positions={[position({ price: 24.1, stop: 0, target1: null })]} />);
    expect(screen.queryByText("跌破 stop")).toBeNull();
    expect(screen.queryByText("未设")).toBeNull();
  });
});

describe("sorting", () => {
  it("puts the largest position first", () => {
    const rows = sortPositions([
      position({ ticker: "SMALL", market_value: 100 }),
      position({ ticker: "BIG", market_value: 900 }),
    ]);
    expect(rows.map((p) => p.ticker)).toEqual(["BIG", "SMALL"]);
  });

  it("sends unquoted positions to the end rather than treating them as zero", () => {
    const rows = sortPositions([
      position({ ticker: "NOPRICE", market_value: null }),
      position({ ticker: "TINY", market_value: 1 }),
      position({ ticker: "BIG", market_value: 900 }),
    ]);
    expect(rows.map((p) => p.ticker)).toEqual(["BIG", "TINY", "NOPRICE"]);
  });

  it("breaks ties by ticker so the order is the same on every render", () => {
    const rows = sortPositions([
      position({ ticker: "ZZZ", market_value: 500 }),
      position({ ticker: "AAA", market_value: 500 }),
    ]);
    expect(rows.map((p) => p.ticker)).toEqual(["AAA", "ZZZ"]);
  });
});

describe("filters", () => {
  const all = [
    position({ ticker: "NVDA", account: "Roth IRA", price: 704.1, stop: 620, target1: 880 }),
    position({ ticker: "KWEB", account: "Chase", price: 26.92, stop: 28, target1: 58 }),
    position({ ticker: "VTI", account: "Chase", price: 309.4, stop: null, target1: null }),
  ];

  it("combines account, search and guard with AND", () => {
    const out = applyFilters(all, { account: "Chase", q: "kw", guard: "flagged" });
    expect(out.map((p) => p.ticker)).toEqual(["KWEB"]);
  });

  it("matches the ticker case-insensitively", () => {
    expect(applyFilters(all, { q: "nvda" }).map((p) => p.ticker)).toEqual(["NVDA"]);
    expect(applyFilters(all, { q: "NVDA" }).map((p) => p.ticker)).toEqual(["NVDA"]);
  });

  it("finds nothing when the terms disagree", () => {
    expect(applyFilters(all, { account: "Roth IRA", q: "kweb" })).toEqual([]);
  });

  it("keeps everything when nothing is asked", () => {
    expect(applyFilters(all, {})).toHaveLength(3);
  });

  it("'未设' means neither level is set", () => {
    expect(applyFilters(all, { guard: "unset" }).map((p) => p.ticker)).toEqual(["VTI"]);
  });
});

describe("empty states", () => {
  it("distinguishes an empty portfolio from an empty filter result", () => {
    const { container: empty } = render(<PositionsTable positions={[]} />);
    const emptyText = empty.textContent;
    cleanup();
    const { container: filtered } = render(
      <PositionsTable positions={[]} filtered totalCount={15} />,
    );
    // Same words in both places would let the owner read a filter as data
    // loss.
    expect(filtered.textContent).not.toBe(emptyText);
    expect(emptyText).toMatch(/还没有持仓/);
    expect(filtered.textContent).toMatch(/没有符合条件/);
  });
});

describe("the quote stamp", () => {
  it("stays calm at four days, which is a normal long weekend", () => {
    const { container } = render(
      <QuoteStampLine stamp={{ asOf: "2026-08-07", ageDays: 4, olderCount: 0 }} />,
    );
    expect(container.textContent).not.toMatch(/天前/);
    expect(container.querySelector("[data-stale]")).toBeNull();
  });

  it("speaks up at five", () => {
    const { container } = render(
      <QuoteStampLine stamp={{ asOf: "2026-08-06", ageDays: 5, olderCount: 0 }} />,
    );
    expect(container.textContent).toMatch(/5 天前/);
    expect(container.querySelector("[data-stale]")).not.toBeNull();
  });

  it("counts how many positions are behind the newest quote", () => {
    const { container } = render(
      <QuoteStampLine stamp={{ asOf: "2026-08-11", ageDays: 0, olderCount: 5 }} />,
    );
    expect(container.textContent).toMatch(/5 个更旧/);
  });

  it("says nothing about older quotes when every one agrees", () => {
    const { container } = render(
      <QuoteStampLine stamp={{ asOf: "2026-08-11", ageDays: 0, olderCount: 0 }} />,
    );
    expect(container.textContent).not.toMatch(/更旧/);
  });
});

describe("the totals row", () => {
  const rows = [
    position({ ticker: "A", market_value: 1000, unrealized_pnl: 100, cost_basis: 900 }),
    position({ ticker: "B", market_value: 500, unrealized_pnl: -50, cost_basis: 550 }),
    position({
      ticker: "C",
      market_value: null,
      unrealized_pnl: null,
      unrealized_pnl_pct: null,
      price: null,
      cost_basis: 300,
    }),
  ];

  it("adds up market value and unrealised P&L", () => {
    render(<PositionsTable positions={rows} />);
    const total = screen.getByRole("row", { name: /总计/ });
    expect(total).toHaveTextContent("$1,500.00");
    expect(total).toHaveTextContent("+$50.00");
  });

  it("does not add up share counts, which are not comparable", () => {
    // 40 shares of one thing plus 40 of another is not 80 of anything.
    render(<PositionsTable positions={rows} />);
    const total = screen.getByRole("row", { name: /总计/ });
    const cells = [...total.querySelectorAll("td")].map((c) => c.textContent);
    expect(cells.some((c) => c === "120")).toBe(false);
  });

  it("counts the rows it is summing, not the whole portfolio", () => {
    render(<PositionsTable positions={rows} />);
    expect(screen.getByRole("row", { name: /总计/ })).toHaveTextContent("总计 3 行");
  });

  it("says how many rows it had to leave out", () => {
    render(<PositionsTable positions={rows} />);
    expect(screen.getByRole("row", { name: /总计/ })).toHaveTextContent(
      /1 个缺报价未计入/,
    );
  });

  it("says nothing of the sort when every row is priced", () => {
    render(<PositionsTable positions={rows.slice(0, 2)} />);
    expect(screen.getByRole("row", { name: /总计/ })).not.toHaveTextContent(/未计入/);
  });

  it("follows the filter, because it totals what is on screen", () => {
    render(<PositionsTable positions={[rows[0]]} />);
    const total = screen.getByRole("row", { name: /总计/ });
    expect(total).toHaveTextContent("$1,000.00");
    expect(total).toHaveTextContent("总计 1 行");
  });

  it("is absent when there is nothing to total", () => {
    render(<PositionsTable positions={[]} />);
    expect(screen.queryByRole("row", { name: /总计/ })).toBeNull();
  });
});

describe("column alignment", () => {
  it("aligns every header the same way as its own cells", () => {
    // Alignment used to be decided by column INDEX (`i >= 2`), written when
    // index 2 was always 股数. Inserting 桶 there right-aligned a text
    // column's header over left-aligned cells -- caught in a browser, not
    // here, because nothing compared the two. jsdom cannot lay out, but it
    // can read the classes, and that is enough for this.
    render(<PositionsTable positions={[position()]} />);
    const heads = screen.getAllByRole("columnheader");
    const cells = Array.from(screen.getByText("NVDA").closest("tr")!.querySelectorAll("td"));

    const side = (el: Element) => (el.className.includes("text-right") ? "right" : "left");
    const mismatched = heads
      .map((th, i) => ({ head: th.textContent, th: side(th), td: cells[i] ? side(cells[i]) : null }))
      .filter((x) => x.td !== null && x.th !== x.td);

    expect(mismatched).toEqual([]);
  });
});


// --- whether each level is resting at the broker -------------------------
//
// The distinction reverses what the row MEANS: a live stop that gets hit
// has already taken the owner out, a planned one is a thing they must act
// on. Rendering them the same makes a call to action look like a receipt.

function levelsOf(container: HTMLElement) {
  return Array.from(container.querySelectorAll("[data-level]")).map((el) => ({
    level: el.getAttribute("data-level"),
    order: el.getAttribute("data-order"),
    text: (el.textContent ?? "").trim(),
  }));
}

describe("each level says whether it is resting at the broker", () => {
  it("renders the same number differently when one is live and one is planned", () => {
    // The control: only the state differs. Asserting "23 is shown" passes
    // for an implementation that renders both the same way.
    render(
      <PositionsTable
        positions={[
          position({ ticker: "AAA", stop: 23, stop_order: "live" }),
          position({ ticker: "BBB", stop: 23, stop_order: "planned" }),
        ]}
      />,
    );

    const [a, b] = ["AAA", "BBB"].map((t) =>
      levelsOf(screen.getByRole("row", { name: new RegExp(t) }) as HTMLElement).find(
        (l) => l.level === "stop",
      ),
    );

    expect(a!.order).toBe("live");
    expect(b!.order).toBe("planned");
    expect(a!.text).not.toBe(b!.text);
  });

  it("marks an unknown level with something that is not a colour", () => {
    // planned and unknown measured 1.86 contrast apart, and the symbol
    // telling them apart is 9px. jsdom cannot see either, and neither can
    // a reader in a hurry -- so the third channel has to be in the text.
    const { container } = render(
      <PositionsTable
        positions={[position({ stop: 55, target1: 66, stop_order: "unknown", target1_order: "planned" })]}
      />,
    );

    const found = levelsOf(container);
    const unknown = found.find((l) => l.order === "unknown")!;
    const planned = found.find((l) => l.order === "planned")!;

    expect(unknown.text).toContain("(");
    expect(unknown.text).toContain(")");
    expect(planned.text).not.toContain("(");
  });
});

describe("target2 is on the page", () => {
  it("shows all three levels", () => {
    const { container } = render(
      <PositionsTable
        positions={[
          position({
            stop: 23, target1: 26.9, target2: 29.1,
            stop_order: "live", target1_order: "planned", target2_order: "live",
          }),
        ]}
      />,
    );

    expect(levelsOf(container).map((l) => l.level)).toEqual([
      "stop", "target1", "target2",
    ]);
  });

  it("writes the no-value mark for a level that was never set, not a zero", () => {
    const { container } = render(
      <PositionsTable positions={[position({ stop: 23, stop_order: "live", target1: null, target2: null })]} />,
    );

    const t2 = levelsOf(container).find((l) => l.level === "target2")!;
    expect(t2.text).toContain("—");
    expect(t2.text).not.toContain("0");
  });
});

describe("a live stop that has already been breached is a contradiction", () => {
  const breached = {
    price: 48.2, price_as_of: "2026-10-16",
    stop: 49.5, stop_order: "live" as const,
    order_as_of: "2026-10-17",
  };

  it("says so, and says which day the price is from", () => {
    // Without the date, "the quote is a week old" reads as "the order
    // broke" -- a sentence false on half its range and perfectly ordinary
    // on the other half.
    const { container } = render(<PositionsTable positions={[position(breached)]} />);

    const note = container.querySelector("[data-order-conflict]")!;
    expect(note).toBeInTheDocument();
    expect(note).toHaveTextContent("2026-10-16");
  });

  it("stays quiet when the same breach is only a planned stop", () => {
    const { container } = render(
      <PositionsTable positions={[position({ ...breached, stop_order: "planned" })]} />,
    );

    expect(container.querySelector("[data-order-conflict]")).toBeNull();
  });

  it("stays quiet when a live stop has not been breached", () => {
    const { container } = render(
      <PositionsTable positions={[position({ ...breached, price: 60 })]} />,
    );

    expect(container.querySelector("[data-order-conflict]")).toBeNull();
  });
});

describe("a response from a backend that does not send these fields yet", () => {
  it("renders without inventing a state", () => {
    // A MISSING KEY, not a null. The two services deploy separately, so
    // the front end runs ahead of the back end on every release, and
    // `undefined !== null` is true while tsc says nothing.
    const older = position({ stop: 23 }) as Partial<Position>;
    delete older.stop_order;
    delete older.target1_order;
    delete older.target2_order;
    delete older.order_as_of;

    const { container } = render(<PositionsTable positions={[older as Position]} />);

    expect(container.textContent).not.toContain("undefined");
    expect(container.textContent).not.toContain("NaN");
    expect(container.querySelector("[data-order-conflict]")).toBeNull();
  });
});


describe("the guard still has exactly six states", () => {
  it("counts them, so a seventh cannot be slipped in", () => {
    // The order state deliberately does NOT live in this enum. `guardOf`
    // is shared by the overview alerts and this table so the two cannot
    // disagree about what "approaching" means, and folding a second
    // dimension in would double the state space -- a shape this repo was
    // BLOCKED over once, with four of six states carrying no assertion.
    expect(Object.keys(GUARD_LABEL).sort()).toEqual(
      ["belowStop", "inBand", "nearStop", "nearTarget", "unquoted", "unset"],
    );
  });
});


describe("the breach disclosure always accounts for the quote's date", () => {
  it("says the date is unknown rather than leaving it out", () => {
    // D9 says the sentence SHALL carry the date. Writing it only when
    // present makes the SHALL conditional, and the reading it protects
    // against -- "the order broke" when the real answer is "the quote is
    // old" -- is WORSE with no date than with an admitted gap.
    const { container } = render(
      <PositionsTable
        positions={[
          position({
            price: 48.2, price_as_of: null,
            stop: 49.5, stop_order: "live",
          }),
        ]}
      />,
    );

    const note = container.querySelector("[data-order-conflict]")!;
    expect(note).toHaveTextContent("报价日");
  });
});


describe("the live / planned difference is readable without colour", () => {
  it("names each state in the text itself", () => {
    // Measured earlier: live and planned sit 4.20 contrast apart plus a
    // weight difference, and the glyph telling them apart is 9px. Those
    // numbers say the two RENDER differently; they do not say a reader
    // scanning the column can tell which is which, and on the real page
    // the owner could not. A word needs no legend and no colour.
    render(
      <PositionsTable
        positions={[
          position({ ticker: "AAA", stop: 23, stop_order: "live" }),
          position({ ticker: "BBB", stop: 23, stop_order: "planned" }),
        ]}
      />,
    );

    const textOf = (t: string) =>
      (
        (screen.getByRole("row", { name: new RegExp(t) }) as HTMLElement)
          .querySelector("[data-level='stop']")?.textContent ?? ""
      ).trim();

    expect(textOf("AAA")).toContain("挂");
    expect(textOf("BBB")).toContain("计");
  });
});

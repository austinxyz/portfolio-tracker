/**
 * The single-ticker page.
 *
 * The cost line here is NOT acquisition cost -- it is the year-to-date
 * basis, starting from a year-start market mark. Both figures are on
 * screen at once because on production NVDA they are $33.87 and $188.62,
 * and this repository has already shipped one number wearing the other's
 * name at a cost of $17,100.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { TickerView } from "@/app/ticker/TickerView";
import type { TickerHistory } from "@/lib/api";
import { accountRing } from "@/app/accounts/money";

afterEach(cleanup);

/** The colour map the page hands in, built the one shared way. Positions,
 *  not this ticker's lots: `ringSegments` colours by rank, so a smaller set
 *  ranks differently and the same account comes out a different colour. */
const POSITIONS = [
  // Deliberately NOT in value order: an ordered fixture cannot tell
  // "coloured by value rank" from "coloured by array position", and this
  // repository has already run a sort probe that stayed green for exactly
  // that reason.
  { account: "RH", market_value: 500 },
  { account: "Roth IRA", market_value: 100 },
  { account: "Chase", market_value: 900 },
] as unknown as Parameters<typeof accountRing>[0];
const COLOR_OF = accountRing(POSITIONS).colorOf;

function history(over: Partial<TickerHistory> = {}): TickerHistory {
  return {
    ticker: "QQQ",
    points: [
      { day: "2026-03-02", price: 610.47, break_before: false },
      { day: "2026-03-03", price: 620.0, break_before: false },
      { day: "2026-04-01", price: 640.0, break_before: false },
    ],
    fills: [
      {
        day: "2026-03-03",
        account: "RH",
        action: "buy",
        shares: 0.4,
        price: 620.0,
        at: 1,
      },
    ],
    lots: [
      {
        account: "RH",
        acquisition: 460.6,
        annual_basis: 627.77,
        steps: [
          { day: "2026-01-01", at: 0, value: 611.68 },
          { day: "2026-03-03", at: 1, value: 627.77 },
        ],
        unavailable: null,
      },
    ],
    no_prices: false,
    ...over,
  };
}

describe("the two bases", () => {
  it("shows both figures, each naming its basis", () => {
    // They differ by design in this fixture. A fixture where they matched
    // could not tell an implementation that reads both from one that reads
    // one twice -- and on the twelve production lots seeded from the Jan-1
    // rows they DO match, so copying production shape would hide it.
    render(<TickerView colorOf={COLOR_OF} history={history()} />);

    const text = document.body.textContent!;
    expect(text).toContain("取得成本");
    expect(text).toContain("年初标记价");
    expect(text).toContain("$460.60");
    expect(text).toContain("$627.77");
  });

  it("never writes a bare 均价", () => {
    render(<TickerView colorOf={COLOR_OF} history={history()} />);

    const text = document.body.textContent!;
    const bare = [...text.matchAll(/均价/g)].filter((m) => {
      const before = text.slice(Math.max(0, m.index! - 6), m.index!);
      return !/取得成本|标记价/.test(before);
    });
    expect(bare.map((m) => text.slice(m.index! - 8, m.index! + 4))).toEqual([]);
  });
});

describe("the fills", () => {
  it("draws one marker per fill and states the count", () => {
    const many = Array.from({ length: 30 }, (_, i) => ({
      day: "2026-03-03",
      account: "RH",
      action: "buy" as const,
      shares: 0.4,
      price: 620,
      at: i / 10,
    }));

    const { container } = render(<TickerView colorOf={COLOR_OF} history={history({ fills: many })} />);

    expect(container.querySelectorAll("[data-fill]")).toHaveLength(30);
    // The count is stated rather than left to be counted off the chart: at
    // 390px these markers overlap into a band by design.
    expect(document.body.textContent).toContain("30");
  });

  it("distinguishes a buy from a sell", () => {
    const { container } = render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          fills: [
            { day: "2026-03-03", account: "RH", action: "buy", shares: 1, price: 620, at: 1 },
            { day: "2026-04-01", account: "RH", action: "sell", shares: 1, price: 640, at: 2 },
          ],
        })}
      />,
    );

    const kinds = [...container.querySelectorAll("[data-fill]")].map((f) =>
      f.getAttribute("data-fill"),
    );
    expect(new Set(kinds)).toEqual(new Set(["buy", "sell"]));
  });

  it("keeps markers out of the stretched SVG", () => {
    // preserveAspectRatio="none" distorts polygon geometry -- measured 1.67
    // aspect on desktop against 0.79 at 390px for the same triangle -- and
    // shape is the buy/sell encoding. Only a static assertion reaches this;
    // the distortion turns no rendering test red.
    const { container } = render(<TickerView colorOf={COLOR_OF} history={history()} />);

    const svg = container.querySelector("svg")!;
    expect(svg.querySelectorAll("polygon")).toHaveLength(0);
    for (const fill of container.querySelectorAll("[data-fill]")) {
      expect(fill.closest("svg")).toBeNull();
    }
  });
});

describe("when a cost line cannot be drawn", () => {
  it("says which reason, and the two reasons read differently", () => {
    const missing = render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          lots: [
            { account: "RH", acquisition: 348.48, annual_basis: null, steps: [], unavailable: "no_baseline" },
          ],
        })}
      />,
    ).container.textContent!;
    cleanup();
    const gap = render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          lots: [
            { account: "RH", acquisition: 348.48, annual_basis: null, steps: [], unavailable: "ledger_gap" },
          ],
        })}
      />,
    ).container.textContent!;

    expect(missing).not.toEqual(gap);
    // Both must actually say something; two different empty strings would
    // satisfy the inequality above.
    expect(missing.length).toBeGreaterThan(20);
    expect(gap.length).toBeGreaterThan(20);
  });

  it("still shows the acquisition figure it does know", () => {
    render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          lots: [
            { account: "RH", acquisition: 348.48, annual_basis: null, steps: [], unavailable: "no_baseline" },
          ],
        })}
      />,
    );

    expect(document.body.textContent).toContain("$348.48");
  });
});

describe("the two kinds of empty", () => {
  it("says there were no fills, without claiming there were no prices", () => {
    const text = render(<TickerView colorOf={COLOR_OF} history={history({ fills: [] })} />).container
      .textContent!;

    expect(text).toContain("没有成交");
    expect(text).not.toContain("没有可画的价格");
  });

  it("says there were no prices, without claiming there were no fills", () => {
    const text = render(
      <TickerView colorOf={COLOR_OF} history={history({ no_prices: true, points: [], fills: [] })} />,
    ).container.textContent!;

    expect(text).toContain("没有可画的价格");
    expect(text).not.toContain("没有成交");
  });
});

describe("colours and ticks come from the shared implementations", () => {
  it("gives an account the same colour the accounts page gives it", async () => {
    // The two surfaces must derive colour from the SAME helper. The defect
    // this guards against shipped once: two pages built their candidate
    // sets differently and one account came out a different colour on
    // each, with both pages' own tests green.
    //
    // The fixtures deliberately differ in MEMBERSHIP, not just order -- the
    // accounts page here carries an extra account this ticker has no lot
    // in. Equal membership could not tell "coloured by key" from "coloured
    // by position".
    const accountsPage = accountRing(POSITIONS);

    render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          lots: [
            { account: "RH", acquisition: 1, annual_basis: 2, steps: [], unavailable: null },
            { account: "Chase", acquisition: 3, annual_basis: 4, steps: [], unavailable: null },
          ],
          fills: [
            { day: "2026-03-03", account: "RH", action: "buy", shares: 1, price: 620, at: 1 },
            { day: "2026-03-03", account: "Chase", action: "buy", shares: 1, price: 615, at: 1 },
          ],
        })}
      />,
    );

    const marker = (account: string) =>
      document.querySelector(`[data-account="${account}"]`) as HTMLElement;

    // Through the same normalisation the marker's inline style went
    // through -- jsdom reports colours as rgb(), and comparing that to a
    // hex literal fails even when the two agree.
    const normalise = (color: string) => {
      const probe = document.createElement("span");
      probe.style.borderBottomColor = color;
      return probe.style.borderBottomColor;
    };

    expect(marker("RH").style.borderBottomColor).toBe(
      normalise(accountsPage.colorOf("RH")),
    );
    expect(marker("Chase").style.borderBottomColor).toBe(
      normalise(accountsPage.colorOf("Chase")),
    );
    // What this case actually pins is that the view uses the colour map it
    // is HANDED. It cannot pin `accountRing`'s internals -- both sides of
    // the comparison call it, so a change inside moves both and this stays
    // green. That half is covered by the accounts page's own ring test.
    //
    // And the two are not the same colour, or the assertions above would
    // hold for an implementation that painted everything one shade.
    expect(marker("RH").style.borderBottomColor).not.toBe(
      marker("Chase").style.borderBottomColor,
    );
  });

  it("labels months with the trend page's rule, not a second copy", async () => {
    const { monthTicks } = await import("@/app/trend/monthTicks");

    const days = [
      "2026-01-28", "2026-01-29", "2026-02-03", "2026-03-02", "2026-04-01",
    ];
    const { container } = render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          points: days.map((day) => ({ day, price: 600, break_before: false })),
          fills: [],
        })}
      />,
    );

    const expected = monthTicks(
      days.map((day) => ({ day, portfolio: 0, benchmarks: {}, break_before: false })),
    ).map((t) => t.label);

    expect(
      [...container.querySelectorAll("[data-month-tick]")].map((t) => t.textContent),
    ).toEqual(expected);
    expect(expected.length).toBeGreaterThan(0);   // or the assertion is vacuous
  });
});

describe("a cost step dated off the trading calendar", () => {
  it("does not collapse to the left edge", () => {
    // A buy on a Saturday produces a step on a date that is not a trading
    // day and therefore not in `points`. Looking the date up and defaulting
    // a miss to index 0 sends that step to x = PAD.left, so the cost line
    // runs backwards across the whole chart mid-sequence.
    //
    // Found on the seeded page: one backward jump, exactly at the Saturday
    // fill. The marker for the same fill was already positioned correctly,
    // which is why measuring markers alone did not catch it.
    const { container } = render(
      <TickerView
        colorOf={COLOR_OF}
        history={history({
          points: [
            { day: "2026-02-26", price: 600, break_before: false },
            { day: "2026-02-27", price: 610, break_before: false },
            { day: "2026-03-02", price: 620, break_before: false },
            { day: "2026-03-03", price: 630, break_before: false },
          ],
          lots: [
            {
              account: "RH",
              acquisition: 400,
              annual_basis: 615,
              steps: [
                { day: "2026-01-01", at: 0, value: 600 },
                { day: "2026-02-28", at: 1.3333, value: 615 },   // Saturday
              ],
              unavailable: null,
            },
          ],
          fills: [],
        })}
      />,
    );

    const xs = container
      .querySelector("[data-cost-line]")!
      .getAttribute("points")!
      .trim()
      .split(/\s+/)
      .map((p) => Number(p.split(",")[0]));

    // Monotonic. A step placed at index 0 by a failed lookup shows up as a
    // jump back to the smallest x in the middle of the sequence.
    for (let i = 1; i < xs.length; i++) {
      expect(xs[i]).toBeGreaterThanOrEqual(xs[i - 1] - 0.05);
    }
  });
});

describe("each basis carries its own percentage", () => {
  /** The figure cell for a label. Asserted non-null before use: a
   *  `?.textContent ?? ""` here would turn "the element is missing" into
   *  "the empty string", and every `not.toContain` below would hold
   *  vacuously. */
  const cell = (container: HTMLElement, label: string) => {
    const el = container.querySelector(`[data-figure="${label}"]`);
    expect(el, `no figure cell labelled ${label}`).not.toBeNull();
    return el!.textContent ?? "";
  };

  it("puts each percentage in the same cell as the basis it divides by", () => {
    // Production NVDA: $33.87 acquired against a $188.62 year-start mark,
    // five times apart. When the two bases are equal an implementation
    // using the wrong one is indistinguishable from one using the right
    // one, so the fixture keeps them far apart on purpose.
    const { container } = render(
      <TickerView
        history={history({
          ticker: "NVDA",
          points: [{ day: "2026-08-21", price: 188.98, break_before: false }],
          fills: [],
          lots: [
            {
              account: "RH",
              acquisition: 33.87,
              annual_basis: 188.62,
              steps: [],
              unavailable: null,
            },
          ],
        })}
        colorOf={COLOR_OF}
      />,
    );

    const acquisition = cell(container, "取得成本");
    const annual = cell(container, "年初标记价基准");

    expect(acquisition).toContain("$33.87");
    expect(acquisition).toContain("+458.0%");
    expect(annual).toContain("$188.62");
    expect(annual).toContain("+0.2%");

    // The load-bearing half. Without these two, an implementation that
    // swaps the percentages passes everything above.
    expect(acquisition).not.toContain("+0.2%");
    expect(annual).not.toContain("+458.0%");
  });
});

describe("the price on screen is dated", () => {
  it("shows the date of the last stored close, not today", () => {
    // `points` does not run to today. A ticker nobody has fetched prices
    // for still has a last row, and a percentage computed from it reads as
    // "right now" far more readily than a price does. Fixed dates, never
    // `new Date()` -- a test that computed today would agree with a broken
    // implementation that also computed today.
    const { container } = render(
      <TickerView
        history={history({
          points: [
            { day: "2026-08-17", price: 600.0, break_before: false },
            { day: "2026-08-18", price: 610.0, break_before: false },
          ],
          fills: [],
        })}
        colorOf={COLOR_OF}
      />,
    );

    const priced = container.querySelector('[data-figure="QQQ"]');
    expect(priced).not.toBeNull();
    expect(priced!.textContent).toContain("2026-08-18");
    // Not the first row either: "shows a date from points" would hold for
    // an implementation that grabbed points[0].
    expect(priced!.textContent).not.toContain("2026-08-17");
  });
});

describe("how a percentage is spelled", () => {
  const lot = (over: Record<string, unknown>) => ({
    account: "RH",
    acquisition: 100,
    annual_basis: 100,
    steps: [],
    unavailable: null,
    ...over,
  });

  it("colours an exactly-zero percentage as a gain", () => {
    // `AccountsTable` and `AccountDetail` both spell it `>= 0`. Picking the
    // other side here would show the same 0 in two colours on two pages --
    // the shape of a defect this repository has already shipped once.
    const { container } = render(
      <TickerView
        history={history({
          points: [{ day: "2026-08-21", price: 100, break_before: false }],
          fills: [],
          lots: [lot({})],
        })}
        colorOf={COLOR_OF}
      />,
    );

    const cell = container.querySelector('[data-figure="取得成本"]')!;
    const pct = [...cell.querySelectorAll("span")].find((s) =>
      s.textContent?.includes("%"),
    );
    expect(pct, "no percentage rendered").toBeDefined();
    expect(pct!.className).toContain("text-gain");
    expect(pct!.className).not.toContain("text-loss");
  });

  it("writes the sign, so colour is not the only encoding", () => {
    const { container } = render(
      <TickerView
        history={history({
          points: [{ day: "2026-08-21", price: 96.6, break_before: false }],
          fills: [],
          lots: [lot({})],
        })}
        colorOf={COLOR_OF}
      />,
    );

    const cell = container.querySelector('[data-figure="取得成本"]')!;
    expect(cell.textContent).toContain("−3.4%");
  });
});

describe("the dividend disclosure", () => {
  it("states the direction, not only the omission", () => {
    // "excludes dividends" alone leaves the reader unable to work out the
    // sign. The trend page's sibling disclosure was rewritten for exactly
    // this reason.
    const { container } = render(
      <TickerView history={history({ fills: [] })} colorOf={COLOR_OF} />,
    );

    const text = container.textContent ?? "";
    expect(text).toContain("不含股息");
    expect(text).toContain("高于");
  });

  it("does not appear when there is no percentage to disclose", () => {
    // The negative branch. Without it an unconditional sentence passes the
    // case above and then claims something about figures that are all
    // dashes -- this repository has printed exactly that kind of
    // unconditional warning before.
    const { container } = render(
      <TickerView
        history={history({ points: [], fills: [], no_prices: true })}
        colorOf={COLOR_OF}
      />,
    );

    expect(container.textContent ?? "").not.toContain("不含股息");
  });
});

describe("the dividend disclosure, when the payload disagrees with itself", () => {
  it("stays away when there are no points even though no_prices is false", () => {
    // The probe that forced this case: the `no_prices` test above is
    // satisfied by an early return that never reaches the footer, so it
    // could not tell whether the footer's own guard existed. This payload
    // -- empty points with no_prices false -- is the state where the guard
    // is the only thing standing, and the two services deploy separately,
    // so "the server never sends that" is not a premise this page may hold.
    const { container } = render(
      <TickerView
        history={history({ points: [], fills: [], no_prices: false })}
        colorOf={COLOR_OF}
      />,
    );

    expect(container.textContent ?? "").not.toContain("不含股息");
    // And the figures really are all dashes, so there is nothing to
    // disclose about -- otherwise this would pass for the wrong reason.
    expect(
      container.querySelector('[data-figure="取得成本"]')!.textContent,
    ).toContain("—");
  });
});

describe("the fills table", () => {
  const threeFills = () =>
    history({
      ticker: "NVDA",
      points: [
        { day: "2026-02-13", price: 171.4, break_before: false },
        { day: "2026-04-17", price: 164.02, break_before: false },
        { day: "2026-07-02", price: 196.31, break_before: false },
      ],
      // OUT OF ORDER on purpose. An already-sorted fixture cannot tell a
      // sorting implementation from one that renders the array as given,
      // and this repository has run exactly that probe and watched it stay
      // green.
      fills: [
        { day: "2026-07-02", account: "Chase", action: "sell" as const, shares: 5, price: 196.31, at: 2 },
        { day: "2026-02-13", account: "RH", action: "buy" as const, shares: 12, price: 171.4, at: 0 },
        { day: "2026-04-17", account: "RH", action: "buy" as const, shares: 8.2007, price: 164.02, at: 1 },
      ],
      lots: [
        { account: "RH", acquisition: 33.87, annual_basis: 188.62, steps: [], unavailable: null },
      ],
    });

  const rows = (container: HTMLElement) =>
    [...container.querySelectorAll("tbody tr")].map((tr) =>
      [...tr.querySelectorAll("td")].map((td) => td.textContent ?? ""),
    );

  it("renders one row per fill with all six columns", () => {
    const { container } = render(
      <TickerView history={threeFills()} colorOf={COLOR_OF} />,
    );

    const body = rows(container);
    expect(body).toHaveLength(3);
    for (const row of body) expect(row).toHaveLength(6);

    const heads = [...container.querySelectorAll("thead th")].map(
      (th) => th.textContent,
    );
    expect(heads).toEqual(["日期", "账户", "方向", "股数", "成交价", "金额"]);
  });

  it("multiplies shares by price for the amount", () => {
    // 8.2007 x 164.02 = 1345.08. Shares deliberately NOT a round number:
    // with 1 share the amount and the price are the same string, and any
    // implementation printing either one passes.
    const { container } = render(
      <TickerView history={threeFills()} colorOf={COLOR_OF} />,
    );

    const row = rows(container).find((r) => r[0] === "2026-04-17")!;
    expect(row[3]).toBe("8.2007");
    expect(row[4]).toBe("$164.02");
    expect(row[5]).toBe("$1,345.08");
  });

  it("orders the rows the way the chart runs, oldest first", () => {
    const { container } = render(
      <TickerView history={threeFills()} colorOf={COLOR_OF} />,
    );

    expect(rows(container).map((r) => r[0])).toEqual([
      "2026-02-13",
      "2026-04-17",
      "2026-07-02",
    ]);
  });
});

describe("two fills on the same day", () => {
  it("keeps the order the server gave, without a second sort key", () => {
    // "Stable" and "then sort by account" are two different answers for
    // this input, so the spec picks one and this pins it. Roth IRA first
    // here even though RH sorts before it alphabetically, and even though
    // Roth IRA is the smaller position.
    const { container } = render(
      <TickerView
        history={history({
          fills: [
            { day: "2026-05-04", account: "Roth IRA", action: "buy", shares: 3, price: 10, at: 1 },
            { day: "2026-05-04", account: "RH", action: "buy", shares: 2, price: 10, at: 1 },
          ],
        })}
        colorOf={COLOR_OF}
      />,
    );

    const accounts = [...container.querySelectorAll("tbody tr")].map(
      (tr) => tr.querySelectorAll("td")[1].textContent,
    );
    expect(accounts).toEqual(["Roth IRA", "RH"]);
  });
});

describe("a ticker with no fills", () => {
  it("renders no table at all, not an empty one with headers", () => {
    // Asserting "no data rows" would pass for an implementation that
    // renders a bare header row -- a table promising columns it has
    // nothing to put in.
    const { container } = render(
      <TickerView history={history({ fills: [] })} colorOf={COLOR_OF} />,
    );

    expect(container.querySelector("table")).toBeNull();
    expect(container.querySelectorAll("thead th")).toHaveLength(0);
    // And the sentence change 24 already established is still the one
    // doing the explaining -- no third kind of empty was added.
    expect(container.textContent ?? "").toContain("没有成交");
  });
});

describe("the table borrows the chart's encodings rather than inventing them", () => {
  const twoAccounts = () =>
    history({
      fills: [
        { day: "2026-03-03", account: "RH", action: "buy", shares: 1, price: 620, at: 1 },
        { day: "2026-03-04", account: "Chase", action: "sell", shares: 1, price: 630, at: 2 },
      ],
    });

  it("gives a row's dot the same colour as that account's marker", () => {
    // Two surfaces on ONE page deriving the same encoding separately is
    // the defect this page already shipped once: `ringSegments` assigns by
    // rank, so a table building its own candidate set hands an account a
    // colour the chart does not.
    const { container } = render(
      <TickerView history={twoAccounts()} colorOf={COLOR_OF} />,
    );

    for (const account of ["RH", "Chase"]) {
      const marker = container.querySelector(
        `[data-account="${account}"]`,
      ) as HTMLElement;
      const dot = container.querySelector(
        `[data-fill-dot="${account}"]`,
      ) as HTMLElement;
      expect(marker, `no marker for ${account}`).not.toBeNull();
      expect(dot, `no dot for ${account}`).not.toBeNull();

      // The marker paints its colour on a border (it is a CSS triangle),
      // the dot on a background. Compare the values, not the properties.
      const markerColour =
        marker.style.borderBottomColor || marker.style.borderTopColor;
      expect(dot.style.background).toBe(markerColour);
    }
  });

  it("aligns every cell the way its own header is aligned", () => {
    // Column by column, by NAME. `PositionsTable` decides alignment by
    // ordinal; inserting a column at index 2 left its header right-aligned
    // over left-aligned cells, and jsdom, the row-height measurement and
    // the visual pass all missed it. This is the only shape that reaches
    // that class of regression.
    const { container } = render(
      <TickerView history={twoAccounts()} colorOf={COLOR_OF} />,
    );

    const dir = (el: Element) =>
      el.className.includes("text-right") ? "right" : "left";
    const heads = [...container.querySelectorAll("thead th")];
    expect(heads.length).toBeGreaterThan(0);

    for (const row of container.querySelectorAll("tbody tr")) {
      const cells = [...row.querySelectorAll("td")];
      expect(cells).toHaveLength(heads.length);
      expect(cells.map(dir)).toEqual(heads.map(dir));
    }

    // And the split is where the design says it is, so a table that
    // aligned everything the same way would not pass by agreeing with
    // itself.
    expect(heads.map(dir)).toEqual([
      "left",
      "left",
      "left",
      "right",
      "right",
      "right",
    ]);
  });
});

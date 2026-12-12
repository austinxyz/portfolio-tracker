/**
 * Two rings and the table between them.
 *
 * Every assertion here reads a NAMED CELL, never a row's text with a marker
 * looked for inside it. This repository shipped "an emptied bucket shows no
 * market value and no share" as a check for a dash anywhere in the row; the
 * market-value cell satisfied it, and the share cell rendered 0.0% for a
 * year.
 */

import { render, screen, cleanup, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CompositionStack } from "../app/composition/CompositionStack";
import { DayCompare } from "../app/composition/DayCompare";

afterEach(cleanup);

const REST = "#cbd5e1";
const CAT = ["#c1", "#c2", "#c3", "#c4", "#c5", "#c6", "#c7"];

const colorOf = (groups: string[]) => (g: string) => {
  const rank = groups.indexOf(g);
  return rank >= 0 && rank < CAT.length ? CAT[rank] : REST;
};

type Fixture = {
  groups?: string[];
  a?: Record<string, number>;
  b?: Record<string, number>;
  dayA?: string;
  dayB?: string;
  asked?: string | null;
};

// Annotated rather than inferred: the defaults would otherwise narrow the
// parameter to their own literal shapes, and every override with different
// keys becomes a type error while vitest runs it happily.
function view({
  groups = ["broad", "china", "lev"],
  a = { broad: 300, china: 100 },
  b = { broad: 500, lev: 100 },
  dayA = "2026-01-02",
  dayB = "2026-08-11",
  asked = null,
}: Fixture = {}) {
  return render(
    <DayCompare
      dayA={dayA}
      dayB={dayB}
      asked={asked}
      groups={groups}
      valuesA={a}
      valuesB={b}
      colorOf={colorOf(groups)}
      restColor={REST}
      labelOf={(g) => g}
    />,
  );
}

/** The wide layout's cell for one group and column. Both layouts are in the
 *  DOM -- CSS picks one -- so a query has to say which it means. */
const wide = (group: string, col: string) =>
  within(
    within(screen.getByTestId("compare-wide")).getByTestId(`row-${group}`),
  ).getByTestId(col);

describe("each ring states its own day and total", () => {
  it("writes both totals", () => {
    view();

    expect(screen.getByTestId("total-a").textContent).toContain("$400.00");
    expect(screen.getByTestId("total-b").textContent).toContain("$600.00");
  });

  it("writes both dates", () => {
    view();

    expect(screen.getByTestId("day-a").textContent).toContain("2026-01-02");
    expect(screen.getByTestId("day-b").textContent).toContain("2026-08-11");
  });

  it("calls the right side the latest priced day, and never today", () => {
    // Quotes can be days stale; calling it "today" would be a lie, and this
    // page already carries one honesty disclosure of the same family.
    const { container } = view();

    expect(container.textContent).toContain("最新报价日");
    expect(container.textContent).not.toContain("今天");
  });

  it("gives a group the same colour in both rings", () => {
    view();

    const arcs = [...document.querySelectorAll("circle[data-slice='broad']")];
    expect(arcs).toHaveLength(2);
    expect(arcs[0].getAttribute("stroke")).toBe(arcs[1].getAttribute("stroke"));
  });
});

describe("the table gives both sides and the difference", () => {
  it("gives amount, share and difference for a group both days hold", () => {
    view();

    expect(wide("broad", "amount-a").textContent).toContain("$300.00");
    expect(wide("broad", "share-a").textContent).toContain("75.0%");
    expect(wide("broad", "amount-b").textContent).toContain("$500.00");
    expect(wide("broad", "share-b").textContent).toContain("83.3%");
    expect(wide("broad", "delta").textContent).toContain("+8.3");
  });

  it("has no column for the difference in money", () => {
    // A per-group change in dollars mixes price moves with buying and
    // selling, and this page exists on the premise that layer height is
    // market value decoupled from returns.
    view();

    expect(screen.queryByTestId("delta-amount")).toBeNull();
    const head = within(screen.getByTestId("compare-wide")).getAllByRole("columnheader");
    expect(head.map((h) => h.textContent).join()).not.toContain("Δ$");
  });
});

describe("a group only one day holds shows dashes, never zeros", () => {
  it("dashes the missing side and the difference", () => {
    view();

    // china is on the left only; lev is on the right only.
    expect(wide("china", "amount-b").textContent).toBe("—");
    expect(wide("china", "share-b").textContent).toBe("—");
    expect(wide("china", "delta").textContent).toBe("—");
    expect(wide("lev", "amount-a").textContent).toBe("—");
    expect(wide("lev", "share-a").textContent).toBe("—");
    expect(wide("lev", "delta").textContent).toBe("—");
  });

  it("puts no zero in the absent cells", () => {
    // `0.0%` is a claim -- that the group was worth nothing that day. The
    // truth is that it was not in the portfolio.
    view();

    const row = within(screen.getByTestId("compare-wide")).getByTestId("row-china");
    const text = row.textContent ?? "";
    expect(text).not.toContain("$0.00");
    expect(text).not.toContain("0.0%");
  });
});

describe("when both sides are the same day, the page says so", () => {
  const same = { dayA: "2026-08-11", dayB: "2026-08-11", a: { broad: 300, china: 100 },
                 b: { broad: 300, china: 100 }, groups: ["broad", "china"] };

  it("still draws both rings", () => {
    view(same);

    expect(document.querySelectorAll("[data-ring]")).toHaveLength(2);
  });

  it("writes that the two sides are the same day", () => {
    // A column of zeros otherwise reads as a year in which nothing moved.
    view(same);

    expect(screen.getByTestId("same-day").textContent).toContain("两侧是同一天");
  });

  it("shows zero differences, not dashes", () => {
    // Both sides are there and the difference really is nothing -- which is
    // a different statement from "this group was not in the portfolio".
    view(same);

    expect(wide("broad", "delta").textContent).toContain("0.0");
    expect(wide("broad", "delta").textContent).not.toBe("—");
  });

  it("says nothing about sameness when the days differ", () => {
    view();

    expect(screen.queryByTestId("same-day")).toBeNull();
  });
});

describe("a snapped selection is still disclosed", () => {
  it("names the date asked for and the one shown", () => {
    view({ asked: "2026-01-01" });

    const note = screen.getByTestId("day-snapped");
    expect(note.textContent).toContain("2026-01-01");
    expect(note.textContent).toContain("2026-01-02");
  });

  it("says nothing when the day shown is the day asked for", () => {
    view();

    expect(screen.queryByTestId("day-snapped")).toBeNull();
  });
});

describe("the table's rows follow the stack's layers", () => {
  it("lists groups in the same order the bands are drawn", () => {
    // Both come from data.groups, but "both read the same source" is a claim
    // about the code, not a check on it -- a later sort in either place would
    // be invisible to any test that only looks at one. So this renders both
    // and compares.
    const groups = ["locked", "blue", "broad", "china"];
    const a = { locked: 300, blue: 200, broad: 100, china: 50 };
    const b = { locked: 400, blue: 250, broad: 120 };

    const stack = render(
      <CompositionStack
        data={{
          points: [
            { day: "2026-01-02", groups: a },
            { day: "2026-08-11", groups: b },
          ],
          groups,
          never_priced: 0,
          never_priced_cost: 0,
        }}
        axis="abs"
        markIndex={null}
        colorOf={colorOf(groups)}
      />,
    );
    const layers = [...stack.container.querySelectorAll("polygon[data-layer]")].map(
      (p) => p.getAttribute("data-layer") ?? "",
    );
    cleanup();

    view({ groups, a, b });
    const rows = [...within(screen.getByTestId("compare-wide")).getAllByTestId(/^row-/)].map(
      (r) => r.getAttribute("data-testid")?.replace("row-", "") ?? "",
    );

    // The table drops groups neither day held; order among the rest is
    // identical, item for item.
    expect(rows).toEqual(layers.filter((g) => rows.includes(g)));
    expect(rows).toEqual(["locked", "blue", "broad", "china"]);
  });
});

describe("the two layouts show the same figures", () => {
  /** Every cell of one layout, keyed by group and column. */
  const cells = (layout: "wide" | "narrow") => {
    const table = screen.getByTestId(`compare-${layout}`);
    const out: Record<string, Record<string, string>> = {};
    for (const row of within(table).getAllByTestId(/^row-/)) {
      const group = row.getAttribute("data-testid")!.replace("row-", "");
      const bag: Record<string, string> = {};
      for (const id of ["amount-a", "share-a", "amount-b", "share-b", "delta"]) {
        bag[id] = within(row).getByTestId(id).textContent ?? "";
      }
      out[group] = bag;
    }
    return out;
  };

  it("matches on every group and every column", () => {
    // Both layouts are in the DOM at once -- CSS picks one -- so two copies
    // of every figure ship on every page load. That is what makes this test
    // mandatory rather than nice to have. Written as a full sweep, not a
    // spot check: this repository has shipped a parity test whose comparison
    // list happened to exempt the one column that had just been added.
    view({
      groups: ["broad", "china", "lev"],
      a: { broad: 300, china: 100 },
      b: { broad: 500, lev: 100 },
    });

    const w = cells("wide");
    const n = cells("narrow");

    expect(Object.keys(n).sort()).toEqual(Object.keys(w).sort());
    for (const group of Object.keys(w)) {
      expect({ group, ...n[group] }).toEqual({ group, ...w[group] });
    }
  });

  it("matches when a group is absent from one side", () => {
    // The dash path formats separately in each layout, so it needs its own
    // sweep rather than riding on the numeric one.
    view({
      groups: ["broad", "china"],
      a: { broad: 300, china: 100 },
      b: { broad: 500 },
    });

    expect(cells("narrow")).toEqual(cells("wide"));
  });
});

describe("sameness is about the dates, not the figures", () => {
  it("says nothing when two different days happen to have identical proportions", () => {
    // The case that separates `dayA === dayB` from "every delta is zero".
    // Same proportions, different totals, different dates: every Δpt is 0.0
    // and the two days are NOT the same day. Two days whose composition
    // matches exactly is a real fact worth seeing -- announcing it as a
    // degenerate view would hide it.
    //
    // Without this input the two rules agree on every fixture here, and a
    // probe swapping them left all 93 tests green.
    view({
      groups: ["broad", "china"],
      a: { broad: 300, china: 100 },
      b: { broad: 600, china: 200 },
      dayA: "2026-01-02",
      dayB: "2026-08-11",
    });

    expect(wide("broad", "delta").textContent).toContain("0.0");
    expect(wide("china", "delta").textContent).toContain("0.0");
    expect(screen.queryByTestId("same-day")).toBeNull();
  });
});

describe("the table markup is legal", () => {
  it("nests no tbody inside another", () => {
    // A table may hold several tbody elements; a tbody may not hold another.
    // The nested form parses differently in a browser than the server
    // rendered it, and React tore the tree down and rebuilt it on every
    // load. jsdom keeps the nesting as written -- which is why every unit
    // test stayed green, and why this assertion can see it at all. The e2e
    // suite passed 28 of 28 too; the only trace was a hydration error in the
    // dev server's log.
    view();

    expect(document.querySelectorAll("tbody tbody")).toHaveLength(0);
    expect(document.querySelectorAll("table table")).toHaveLength(0);
  });
});

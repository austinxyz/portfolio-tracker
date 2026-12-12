/**
 * The composition page's copy and its two kinds of empty.
 *
 * Every disclosure here carries a NEGATIVE case. A sentence printed
 * unconditionally passes any test that only asserts it appears -- and this
 * repository has shipped exactly that: a warning about unmeasured days
 * printed on a run where every day was measured.
 */

import { describe, it, expect, afterEach } from "vitest";
import { render, cleanup } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";

import { CompositionView } from "@/app/composition/CompositionView";
import type { CompositionOut } from "@/lib/api";

afterEach(cleanup);

const COLOR_OF = (group: string) => `var(--color-${group})`;

function data(over: Partial<CompositionOut> = {}): CompositionOut {
  return {
    points: [
      { day: "2026-01-02", groups: { broad: 200, china: 100 } },
      { day: "2026-01-05", groups: { broad: 240, china: 100 } },
    ],
    groups: ["broad", "china"],
    never_priced: 0,
    never_priced_cost: 0,
    ...over,
  };
}

const view = (over: Partial<CompositionOut> = {}, dim: "bucket" | "account" = "bucket") =>
  render(
    <CompositionView
      data={data(over)}
      dim={dim}
      axis="share" markIndex={null}
      colorOf={COLOR_OF}
      labelOf={(g) => g}
    />,
  );

describe("the bucket retroactivity disclosure", () => {
  it("appears on the bucket tab", () => {
    expect(view().container.textContent).toContain("回溯");
  });

  it("does not appear on the account tab", () => {
    // The negative case, and the one that matters: account membership is
    // not rewritten when anything is reclassified, so the sentence would
    // be false there. Asserting only that it appears passes an
    // implementation that prints it on both tabs.
    expect(view({}, "account").container.textContent).not.toContain("回溯");
  });
});

describe("the disagreement with the trend page", () => {
  it("names what BOTH pages do, not just this one", () => {
    // "This page carries missing quotes forward" alone is not a
    // comparison: the reader still does not know what the other page does,
    // which is the only reason the sentence exists.
    const text = view().container.textContent ?? "";
    expect(text).toContain("结转");
    expect(text).toContain("趋势页");
    expect(text).toContain("整天排除");
  });
});

describe("the never-priced count", () => {
  it("says how many and how much when there are some", () => {
    const warn = view({ never_priced: 3, never_priced_cost: 4812.6 }).container
      .querySelector("[data-never-priced]");
    expect(warn).not.toBeNull();
    expect(warn!.textContent).toContain("3 个持仓");
    expect(warn!.textContent).toContain("$4,812.60");
  });

  it("says nothing when every holding was priced at least once", () => {
    // A never-priced holding contributes 0 to every layer, so the chart is
    // identical either way -- this count is the only observation point,
    // and an unconditional version of it would be a lie on this data.
    //
    // Asserted on the ELEMENT, not on a substring: the carry-forward
    // sentence a few lines above also contains the characters 个持仓, so a
    // text match here fails for a reason that has nothing to do with the
    // count. That is exactly how a negative assertion ends up proving
    // something other than what it names.
    expect(view().container.querySelector("[data-never-priced]")).toBeNull();
  });
});

describe("the two kinds of empty", () => {
  it("says there is nothing to draw when nothing was ever priced", () => {
    const { container } = view({
      points: [],
      groups: [],
      never_priced: 12,
      never_priced_cost: 38204.1,
    });

    expect(container.textContent).toContain("没有可画的报价");
    expect(container.textContent).toContain("12 个持仓");
    // And no chart at all -- an empty stack is not a drawing of anything.
    expect(container.querySelector("polygon")).toBeNull();
  });

  it("draws a single group normally, with no empty-state copy at all", () => {
    // NOT an empty state: one layer filling the frame is a correct chart.
    // The two must not be collapsed -- they call for opposite actions.
    const { container } = view({
      points: [{ day: "2026-01-02", groups: { broad: 200 } }],
      groups: ["broad"],
    });

    expect(container.querySelectorAll("polygon")).toHaveLength(1);
    expect(container.textContent).not.toContain("没有可画的报价");
  });
});

describe("the legend", () => {
  it("lists the groups in the order the layers are drawn", () => {
    // Both read one table. A legend built from its own sort would agree
    // today and diverge the first time either changed.
    const { container } = view();

    const legend = [...container.querySelectorAll("[data-legend]")].map((l) =>
      l.getAttribute("data-legend"),
    );
    const layers = [...container.querySelectorAll("polygon")].map((p) =>
      p.getAttribute("data-layer"),
    );
    expect(legend).toEqual(layers);
  });
});

describe("a group that stopped being priced", () => {
  /** Present in the window, absent on the LAST day -- which is where the
   *  legend reads its figures from. Found in the browser: the seeded
   *  E*TRADE account holds one ticker that stops being quoted mid-window,
   *  and the legend rendered it as "$0.00". */
  const dropped: CompositionOut = {
    points: [
      { day: "2026-01-02", groups: { broad: 200, gone: 50 } },
      { day: "2026-01-05", groups: { broad: 240 } },
    ],
    groups: ["broad", "gone"],
    never_priced: 0,
    never_priced_cost: 0,
  };

  const legendFor = (axis: "share" | "abs") =>
    render(
      <CompositionView
        data={dropped}
        dim="bucket"
        axis={axis} markIndex={null}
        colorOf={(g) => `var(--color-${g})`}
        labelOf={(g) => g}
      />,
    ).container.querySelector('[data-legend="gone"]')!.textContent;

  it("reads a dash, not a zero, in the absolute view", () => {
    // $0.00 is a number the owner could act on; "we cannot price this any
    // more" is not, and the two must not look alike. Same rule the rest of
    // the console follows -- NO_VALUE, never 0.
    expect(legendFor("abs")).toContain("—");
    expect(legendFor("abs")).not.toContain("$0.00");
  });

  it("reads a dash, not 0.0%, in the share view", () => {
    expect(legendFor("share")).toContain("—");
    expect(legendFor("share")).not.toContain("0.0%");
  });
});

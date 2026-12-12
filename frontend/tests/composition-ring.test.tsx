/**
 * The ring, on its own.
 *
 * It used to own the legend too. With two rings described by one table the
 * figures belong to neither, so those assertions moved to
 * `composition-table.test.tsx` -- amounts and shares per cell, the dash for
 * an absent side, the fold, the same-day disclosure. What is left here is
 * what a single ring is still responsible for.
 */

import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DayRing } from "../app/composition/DayRing";

afterEach(cleanup);

const SEGMENTS = [
  { key: "broad", label: "broad", share: 75, color: "#c1" },
  { key: "china", label: "china", share: 25, color: "#c2" },
];

describe("a ring draws the segments it is handed", () => {
  it("draws one arc per segment", () => {
    render(
      <DayRing side="a" day="2026-01-02" caption="选定日" total={400} segments={SEGMENTS} />,
    );

    expect(document.querySelectorAll("circle[data-slice]")).toHaveLength(2);
  });

  it("derives nothing itself", () => {
    // The page resolves colour once and hands it down, so the same group is
    // the same colour in both rings and in the stack above them. A ring that
    // picked its own would be a second derivation -- this repository has
    // given one account two colours on two pages that way.
    render(
      <DayRing side="a" day="2026-01-02" caption="选定日" total={400} segments={SEGMENTS} />,
    );

    const arc = document.querySelector("circle[data-slice='broad']");
    expect(arc?.getAttribute("stroke")).toBe("#c1");
  });
});

describe("a ring says which day and which side it is", () => {
  it("writes the day and the total", () => {
    render(
      <DayRing side="b" day="2026-08-11" caption="最新报价日" total={600} segments={SEGMENTS} />,
    );

    expect(screen.getByTestId("day-b").textContent).toContain("2026-08-11");
    expect(screen.getByTestId("total-b").textContent).toContain("$600.00");
  });

  it("takes its side from a prop, not from its caption", () => {
    // Deriving the identifier from display text couples the two, and the
    // caption is the half that gets reworded.
    render(
      <DayRing side="a" day="2026-08-11" caption="随便什么字" total={600} segments={SEGMENTS} />,
    );

    expect(screen.getByTestId("day-a")).toBeDefined();
    expect(screen.queryByTestId("day-b")).toBeNull();
  });

  it("shows the caption", () => {
    render(
      <DayRing side="a" day="2026-01-02" caption="选定日" total={400} segments={SEGMENTS} />,
    );

    expect(screen.getByText("选定日")).toBeDefined();
  });
});

/**
 * The percentage a price sits at relative to a cost basis.
 *
 * ONE function, not a branch per call site. Five things make the answer
 * undefined -- basis null, basis zero, basis non-finite, price missing --
 * and scattering them through JSX is how "basis is 0" and "basis is null"
 * end up in different fallbacks. A `?? 0` fallback has already cost this
 * page one real bug (a Saturday fill landing at x=0, drawing the cost line
 * backwards) and one vacuous assertion.
 */

import { describe, it, expect } from "vitest";

import { pctOf } from "@/app/ticker/pct";

describe("pctOf", () => {
  it("measures the same price against two bases that differ five times", () => {
    // The production NVDA shape: $33.87 acquired against a $188.62
    // year-start mark. BOTH in one case on purpose -- when the two bases
    // are equal, an implementation using the wrong one is indistinguishable
    // from one using the right one, and this repository has already paid
    // $17,100 for a figure wearing another basis's name.
    const price = 188.98;

    expect(pctOf(price, 33.87)).toBeCloseTo(4.5796, 3);
    expect(pctOf(price, 188.62)).toBeCloseTo(0.0019, 3);
  });

  it("is negative when the price sits below the basis", () => {
    expect(pctOf(96.6, 100)).toBeCloseTo(-0.034, 6);
  });

  it("is exactly zero when the price equals the basis", () => {
    // Not `null`, not "no answer" -- zero is a real answer, and the view
    // colours it as a gain. See the colour case in the view tests.
    expect(pctOf(100, 100)).toBe(0);
  });
});

describe("pctOf has no answer when", () => {
  it("the basis is null", () => {
    // Both refusals in change 24 (`no_baseline`, `ledger_gap`) leave
    // `annual_basis` null, and production has lots in both states.
    expect(pctOf(188.98, null)).toBeNull();
  });

  it("the basis is zero", () => {
    // Not a 100% gain. `avg_cost` can be 0, and dividing by it puts
    // Infinity on screen.
    expect(pctOf(188.98, 0)).toBeNull();
  });

  it("the basis is NaN", () => {
    expect(pctOf(188.98, NaN)).toBeNull();
  });

  it("the basis is Infinity", () => {
    // The ONLY case separating `Number.isFinite` from `!isNaN`. Without
    // it both spellings pass, and an infinite basis divides to a flat
    // "+0.0%" -- a number on screen that reads as a fact.
    expect(pctOf(188.98, Infinity)).toBeNull();
  });

  it("there is no current price", () => {
    // A ticker with no stored quotes has no numerator at all.
    expect(pctOf(null, 33.87)).toBeNull();
  });

  it("the current price is itself not a finite number", () => {
    // The numerator gets the same guard as the denominator. Asserting only
    // the null case would leave `Number.isFinite(current)` untested on the
    // side that actually distinguishes it from a plain null check.
    expect(pctOf(NaN, 33.87)).toBeNull();
    expect(pctOf(Infinity, 33.87)).toBeNull();
  });
});

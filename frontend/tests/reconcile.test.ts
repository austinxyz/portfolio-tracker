import { describe, expect, it } from "vitest";

import { reconcile } from "../app/overview/reconcile";

/**
 * The residual: two independent routes to this year's P&L, subtracted.
 *
 *     end value - reconcile_start - reconcile_flow  ==  reconcile_ledger
 *
 * The right side walks each lot's own ledger; the left takes a market value
 * from /summary and a sum over the trade table from /annual. Only this page
 * holds both responses, so the subtraction happens here -- and every
 * operand arrives from the server, because computing one of them locally
 * would join the two routes into one and make the check unable to fail.
 *
 * Measured once in production: the left side came out $5.46 above the
 * ledger -- about 0.001% of the year-start value, three orders of magnitude
 * under the threshold. The figures below are synthetic and reconcile
 * exactly.
 */

/** The shape this function reads, filled with a clean reconciliation. */
function inputs(over: Record<string, unknown> = {}) {
  return {
    reconcile_start: 200_000.0,
    reconcile_flow: -12_000.0,
    // 218,000 - 200,000 - (-12,000). The base fixture reconciles EXACTLY,
    // so every case below measures only what it adds. Seeded with a residual
    // of its own instead, each expectation would be off by it and the
    // arithmetic would read as a rounding problem.
    reconcile_ledger: 30_000.0,
    reconcile_excluded: 0,
    end_value: 218_000.0,
    positions_missing_price: 0,
    ...over,
  };
}

describe("production, as measured on 2026-08-26", () => {
  it("is quiet: $5.46 against a threshold of about $200", () => {
    const out = reconcile(inputs({ reconcile_ledger: 29_994.54 }));

    expect(out.kind).toBe("ok");
    if (out.kind !== "ok") return;
    expect(out.residual).toBeCloseTo(5.46, 2);
    expect(out.threshold).toBeCloseTo(200.0, 2);
  });
});

describe("the threshold's denominator", () => {
  // TWO cases, and neither alone reaches the denominator. Only the first
  // separates year-start value from P&L; only the second separates a real
  // threshold from an implementation that never warns.

  it("stays quiet when the P&L is near zero and the residual is small", () => {
    // The year's gains and losses offset. A threshold measured against P&L
    // divides by ~0 here and reports an enormous disagreement over $5.46.
    const out = reconcile(
      inputs({
        reconcile_ledger: 0.01,
        end_value: 200_000.0 - 12_000.0 + 0.01 + 5.46,
      }),
    );

    expect(out.kind).toBe("ok");
  });

  it("warns when the residual reaches one percent of the year-start value", () => {
    const residual = 200_000.0 * 0.01;
    const out = reconcile(
      inputs({ end_value: 218_000.0 + residual }),
    );

    expect(out.kind).toBe("residual");
  });

  it("uses the year-start value, so a bigger portfolio tolerates more", () => {
    // $600 is over the threshold on a $492k year-start and under it on a
    // $6m one. A fixed dollar amount would answer the same both times.
    const small = reconcile(inputs({ end_value: 218_000.0 + 600 }));
    const large = reconcile(
      inputs({
        reconcile_start: 6_000_000,
        end_value: 218_000.0 + 600 + (6_000_000 - 200_000.0),
      }),
    );

    expect(small.kind).toBe("residual");
    expect(large.kind).toBe("ok");
  });
});

describe("the direction of the residual", () => {
  it("reports a positive residual as market value outrunning the ledger", () => {
    const out = reconcile(inputs({ end_value: 218_000.0 + 5_460.12 }));

    expect(out.kind).toBe("residual");
    if (out.kind !== "residual") return;
    expect(out.direction).toBe("value_ahead");
    expect(out.residual).toBeCloseTo(5_460.12, 2);
  });

  it("reports a negative residual the other way round", () => {
    // The half of the domain a one-sided implementation still reads
    // plausibly on. `OVERSTATED BY -35,418.82` is the shape being avoided.
    const out = reconcile(inputs({ end_value: 218_000.0 - 5_460.12 }));

    expect(out.kind).toBe("residual");
    if (out.kind !== "residual") return;
    expect(out.direction).toBe("ledger_ahead");
    expect(out.residual).toBeCloseTo(-5_460.12, 2);
  });

  it("reports the threshold amount so the page can say what was crossed", () => {
    const out = reconcile(inputs({ end_value: 218_000.0 + 5_460.12 }));

    if (out.kind !== "residual") throw new Error("expected a residual");
    // An amount, not a ratio: the annual card may not render a `%`, and the
    // page says what tripped rather than by how much.
    expect(out.threshold).toBeCloseTo(200_000.0 * 0.001, 2);
  });
});

describe("when the two sides disagree about which lots are priced", () => {
  it("says so instead of reporting a residual", () => {
    // `get_portfolio_summary` excludes on list_positions' get_price;
    // annual_performance uses _latest_prices. That independence is wanted --
    // it is what lets the check fail -- but it means "which lots have a
    // price" has two implementations. When they disagree the residual
    // describes the disagreement about the SETS, not about the arithmetic,
    // and saying "the ledger is out by $50,000" would be a false alarm that
    // spends the credibility of the real ones.
    const out = reconcile(
      inputs({ reconcile_excluded: 2, positions_missing_price: 1 }),
    );

    expect(out.kind).toBe("sets_disagree");
  });

  it("is content when both sides exclude the same number", () => {
    const out = reconcile(
      inputs({ reconcile_excluded: 2, positions_missing_price: 2 }),
    );

    expect(out.kind).toBe("ok");
  });
});

describe("when the response predates the fields", () => {
  it("stays quiet rather than computing with undefined", () => {
    // Vercel and Render deploy separately. In the window where the frontend
    // is ahead, the response does not carry these KEYS -- and `undefined !==
    // null` is true, so a null check passes them straight through into
    // arithmetic and renders NaN. The type says `number`, so tsc says
    // nothing. This tests a MISSING key, not a null value.
    const partial = inputs() as Record<string, unknown>;
    delete partial.reconcile_start;
    delete partial.reconcile_flow;
    delete partial.reconcile_ledger;

    const out = reconcile(partial as never);

    expect(out.kind).toBe("unavailable");
  });

  it("stays quiet when the end value is missing too", () => {
    const partial = inputs() as Record<string, unknown>;
    delete partial.end_value;

    const out = reconcile(partial as never);

    expect(out.kind).toBe("unavailable");
  });
});

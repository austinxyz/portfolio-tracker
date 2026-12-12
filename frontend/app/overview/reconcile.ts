/**
 * Two independent routes to this year's P&L, subtracted.
 *
 *     end value - reconcile_start - reconcile_flow  ==  reconcile_ledger
 *
 * The right side walks each lot's own ledger. The left takes a market value
 * from /summary and a sum over the trade table from /annual. The identity is
 * algebraic rather than approximate, so a residual is zero whenever the
 * average-cost replay is self-consistent -- which is exactly why the two
 * sides must be computed differently. Recomputing either one here would
 * join them into a single route and leave a check that cannot fail.
 *
 * Only this page holds both responses, which is why the subtraction lives
 * in the frontend. Every operand arrives from the server.
 *
 * Measured once in production: the left side came out $5.46 above the
 * ledger -- about 0.001% of the year-start value. The most likely source is
 * already known:
 * cost_basis.py adds a purchase to the pool at qty * price with no fees
 * while annual.py takes a sale's proceeds net of them. Surfacing that is
 * the point; reconciling it away is a different change.
 */

/**
 * The residual must exceed this fraction of the YEAR-START VALUE to be
 * reported.
 *
 * Not a fraction of the P&L. The year's gains and losses can offset to
 * nearly zero, and a ratio against that explodes -- the warning would open
 * and close with the market rather than with the arithmetic. The year-start
 * value is large, stable, and the same order of magnitude as the residual.
 *
 * WHAT IT CANNOT CATCH, stated rather than implied: the residual tracks
 * TRADING VOLUME while this denominator tracks PORTFOLIO SIZE. The two are
 * unhitched, so an algorithmic disagreement smaller than the threshold
 * amount stays invisible. Both alternatives are worse -- a fixed dollar
 * figure does not scale, and P&L as the denominator explodes -- so the
 * figure stands as a CALIBRATION, not a law: 0.1% is about 90x the residual
 * measured in production. If the known component (buy fees) ever approaches
 * it, this needs rethinking rather than raising.
 */
export const RESIDUAL_THRESHOLD_FRACTION = 0.001;

/** Everything the subtraction needs, all of it from the server. */
export interface ReconcileInput {
  reconcile_start: number;
  reconcile_flow: number;
  reconcile_ledger: number;
  reconcile_excluded: number;
  end_value: number;
  positions_missing_price: number;
}

export type ReconcileResult =
  /** The response predates these fields, or one of them is not a number. */
  | { kind: "unavailable" }
  /**
   * The two sides do not agree on which lots are priced, so the residual
   * describes THAT rather than the arithmetic.
   */
  | { kind: "sets_disagree"; reconcileExcluded: number; positionsMissingPrice: number }
  | { kind: "ok"; residual: number; threshold: number }
  | {
      kind: "residual";
      residual: number;
      threshold: number;
      /**
       * Which way round. Reported rather than left for the caller to derive
       * from the sign: a direction word is only true on half its domain, and
       * on the other half it reads perfectly plausibly.
       */
      direction: "value_ahead" | "ledger_ahead";
    };

/**
 * A real number, present.
 *
 * Not `x !== null` and not `!!x`. Across a service boundary the failure is a
 * MISSING KEY, not a null -- Vercel and Render deploy separately, and in the
 * window where the frontend is ahead the response simply lacks these
 * properties. `undefined !== null` is true, so a null check passes it into
 * arithmetic and renders NaN, and the declared type keeps tsc silent.
 *
 * Truthiness is wrong in the other direction: `reconcile_flow` is legitimately
 * 0 in a year with no trades, and `reconcile_start` is 0 for a portfolio
 * opened this year.
 *
 * EXPORTED so the card that renders these fields uses the same rule as the
 * function that reconciles them. Guarding here and reading the fields raw
 * over there is one rule with two implementations, and the half without the
 * guard printed "−$NaN" onto the card for the length of a partial deploy.
 */
export function present(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function reconcile(input: ReconcileInput): ReconcileResult {
  const {
    reconcile_start,
    reconcile_flow,
    reconcile_ledger,
    reconcile_excluded,
    end_value,
    positions_missing_price,
  } = input ?? ({} as ReconcileInput);

  if (
    !present(reconcile_start) ||
    !present(reconcile_flow) ||
    !present(reconcile_ledger) ||
    !present(end_value) ||
    !present(reconcile_excluded) ||
    !present(positions_missing_price)
  ) {
    return { kind: "unavailable" };
  }

  // Checked BEFORE the subtraction. "Which lots have a price" has two
  // implementations -- get_portfolio_summary excludes on list_positions'
  // get_price, annual_performance uses _latest_prices -- and that
  // independence is wanted, because it is what lets the check fail at all.
  // But when the two sets differ, the residual is measuring the difference
  // between the SETS. Reporting it as an arithmetic disagreement would be a
  // false alarm, and false alarms spend the credibility of real ones.
  if (reconcile_excluded !== positions_missing_price) {
    return {
      kind: "sets_disagree",
      reconcileExcluded: reconcile_excluded,
      positionsMissingPrice: positions_missing_price,
    };
  }

  const residual = end_value - reconcile_start - reconcile_flow - reconcile_ledger;
  const threshold = Math.abs(reconcile_start) * RESIDUAL_THRESHOLD_FRACTION;

  if (Math.abs(residual) <= threshold) {
    return { kind: "ok", residual, threshold };
  }

  return {
    kind: "residual",
    residual,
    threshold,
    direction: residual > 0 ? "value_ahead" : "ledger_ahead",
  };
}

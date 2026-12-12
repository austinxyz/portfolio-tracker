import type { Position } from "@/lib/api";
import { ringSegments } from "../palette";

/**
 * Group positions into per-account money, keeping "we could not add this
 * up" distinct from "this really is zero".
 *
 * The two are indistinguishable from a total: `[].reduce((s, x) => s + x, 0)`
 * is 0, and so is the sum over three positions that all came back with
 * `market_value: null`. So the criterion here is never the total — it is
 * how many positions contributed to it. An account that holds something
 * but could price none of it yields nulls; an account that holds nothing
 * yields zeros.
 *
 * This mirrors the backend's own stance on `positions_missing_price`: a
 * nonzero count means the total understates the portfolio, not that those
 * positions are worth nothing.
 *
 * Shared with the overview's per-account bars so the two surfaces cannot
 * disagree about what an account is worth.
 */
export interface AccountMoney {
  /** Positions held in the account, priced or not. */
  count: number;
  /** Positions that contributed to the sums. The load-bearing number. */
  priced: number;
  /** `count - priced`. Nonzero means the money below is an understatement. */
  missing: number;
  value: number | null;
  basis: number | null;
  unrealized: number | null;
  /** Null when basis is 0: `0/0` is not `0%`. */
  pct: number | null;
  /**
   * Sum over the positions whose `day_change` is not null. Null when none
   * of them is, which is NOT the same as zero -- and the amount alone
   * cannot tell the two apart, since a null contributes nothing either way.
   */
  dayChange: number | null;
  /** How many positions contributed to `dayChange`. `count - dayComparable`
   *  is the figure the tables print as "N 无对比日", and it is the only
   *  place "skipped" and "added as zero" look different. */
  dayComparable: number;
  /** `dayChange` over those same positions' market value on `D_prev`.
   *  Null when that denominator is 0 -- `0/0` is not `0%`. */
  dayPct: number | null;
}

/** The day figures for a group. Shared by the account and bucket views so
 *  the two cannot disagree about what "no comparable day" does. */
export function dayOf(positions: Position[]): {
  dayChange: number | null;
  dayComparable: number;
  dayPct: number | null;
} {
  const comparable = positions.filter((p) => p.day_change !== null);
  const dayChange = comparable.length
    ? comparable.reduce((s, p) => s + (p.day_change ?? 0), 0)
    : null;
  // The prior day's MARKET VALUE of exactly the positions in the numerator.
  // Not cost -- the two both produce a number and are indistinguishable
  // wherever they happen to be equal, which is how a card in this repo once
  // shipped measured from the wrong basis. Not all positions either: an
  // incomparable one in the denominator understates every percentage, and
  // an understated percentage reads as an ordinary one.
  const prevValue = comparable.reduce(
    (s, p) => s + p.current_shares * (p.prev_price ?? 0),
    0,
  );
  return {
    dayChange,
    dayComparable: comparable.length,
    dayPct: dayChange !== null && prevValue !== 0 ? (dayChange / prevValue) * 100 : null,
  };
}

export function accountMoney(positions: Position[]): AccountMoney {
  const count = positions.length;
  const priced = positions.filter((p) => p.market_value !== null);

  // Holds something, priced none of it. Nothing here can be added up, and
  // rendering the 0 that the reduce below would produce would claim the
  // account is empty.
  if (count > 0 && priced.length === 0) {
    return {
      count,
      priced: 0,
      missing: count,
      value: null,
      basis: null,
      unrealized: null,
      pct: null,
      // An unpriced position can still have a day figure: the two come
      // from different price rows, and one being absent does not imply
      // the other is.
      ...dayOf(positions),
    };
  }

  const value = priced.reduce((s, p) => s + (p.market_value ?? 0), 0);
  // Over the priced positions only. Including an unquoted position's cost
  // here would pair a partial market value with a complete cost and report
  // an unrealised loss that nobody has.
  const basis = priced.reduce((s, p) => s + p.cost_basis, 0);
  const unrealized = priced.reduce((s, p) => s + (p.unrealized_pnl ?? 0), 0);

  return {
    count,
    priced: priced.length,
    missing: count - priced.length,
    value,
    basis,
    unrealized,
    pct: basis === 0 ? null : (unrealized / basis) * 100,
    ...dayOf(positions),
  };
}

/** Every account named by the positions, in first-seen order. */
export function groupByAccount(positions: Position[]): Map<string, AccountMoney> {
  const buckets = new Map<string, Position[]>();
  for (const p of positions) {
    const bucket = buckets.get(p.account);
    if (bucket) bucket.push(p);
    else buckets.set(p.account, [p]);
  }
  return new Map([...buckets].map(([name, ps]) => [name, accountMoney(ps)]));
}

/** The account colour ring, built the ONE way every surface must build it.
 *
 * Candidates are accounts grouped from POSITIONS whose value is priced.
 * Both halves matter and both were learned the hard way:
 *
 *   grouped from positions, because the accounts endpoint also returns an
 *   account holding nothing -- which reports 0 rather than null, passes a
 *   "priced" test, and consumes one of seven categorical colours. At eight
 *   production accounts that was enough to fold a real account into the
 *   remainder on one page while another still drew it in cat7.
 *
 *   ordered by priced value, because `ringSegments` assigns colour by rank.
 *   A surface that hands it its own smaller set, or equal values, gets a
 *   different ranking and therefore different colours for the same account.
 *
 * Any new surface that colours by account calls THIS, never `ringSegments`
 * with a set of its own.
 */
export function accountRing(positions: Position[]) {
  const money = groupByAccount(positions);
  return ringSegments(
    [...money.entries()]
      .filter(([, m]) => m.value !== null)
      .map(([name, m]) => ({ key: name, value: m.value as number })),
  );
}

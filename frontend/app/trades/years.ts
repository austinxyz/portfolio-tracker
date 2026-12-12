import type { Trade } from "@/lib/api";

/**
 * Years, expressed entirely in the date range that already exists.
 *
 * There is deliberately no `year` key in the URL. Two keys for one
 * condition force an answer to "what does `year=2025&from=2026-03-01`
 * mean", and every answer is wrong at some entry point — a link from
 * another page, a hand-typed URL, a stale bookmark.
 *
 * So a year chip writes `from` and `to`, and its selected state is read
 * back off them. A range that is not exactly one calendar year selects no
 * chip, which is correct: it does not belong to a year.
 */

export function yearRange(year: number): { from: string; to: string } {
  return { from: `${year}-01-01`, to: `${year}-12-31` };
}

/** The year a range denotes, or null when it denotes something else.
 *
 * Both ends are required and both must match. Reading the year off `from`
 * alone would highlight 2025 for a range that runs to March 2026. */
export function yearOf(range: { from?: string; to?: string }): number | null {
  if (!range.from || !range.to) return null;
  const year = Number(range.from.slice(0, 4));
  const { from, to } = yearRange(year);
  return range.from === from && range.to === to ? year : null;
}

/** The years the ledger actually touches, newest first.
 *
 * Derived, never a hard-coded list: a fixed list silently loses a year
 * every New Year's Day and nothing raises a hand. An empty ledger offers
 * no chips at all — a chip that returns nothing teaches the reader to
 * distrust the whole bar.
 */
export function ledgerYears(trades: Trade[]): number[] {
  const years = new Set(trades.map((t) => Number(t.trade_date.slice(0, 4))));
  return [...years].sort((a, b) => b - a);
}

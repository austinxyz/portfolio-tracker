/**
 * The trend page's two switches, and the ONE place its URL is built.
 *
 * TWO keys. A single key consumed by two things is a defect this console
 * has shipped: on /positions the `account` key served both the filter bar
 * and the selected row, so opening a holding also filtered the table --
 * chip lit, count dropped, and a "clear filter" link nobody had asked for.
 * Both halves had passing tests and only a click in a browser showed it.
 *
 * One URL builder, guarded by a count. The trades page once grew a third
 * exit -- a GET form rebuilding the whole query string from its own fields
 * -- which silently dropped the bucket filter, and the two builders that
 * were tested stayed green.
 */

import { snapDay, type SnappedDay } from "../../lib/day-snap";
import { SLICE_KEY } from "./slice";

export const DAY_KEY = "day";

/** This page's path, written once. */
export const TREND_PATH = "/trend";

export interface TrendQuery {
  /** The raw `slice` value, unparsed. Parsing lives in `slice.ts`. */
  slice: string;
  /** As written in the URL, unvalidated. Which days exist is a fact about
   *  the fetched series, and this is read before the fetch. Required
   *  rather than optional: an omitted field is exactly how a link on this
   *  page would quietly stop carrying the day. */
  day: string | null;
}

type Raw = Record<string, string | string[] | undefined>;

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

export function readTrend(params: Raw): TrendQuery {
  return {
    slice: one(params[SLICE_KEY]) ?? "all",
    day: one(params[DAY_KEY]) ?? null,
  };
}

/** The current URL with some of it changed. Every link on this page goes
 *  through here, so neither switch can drop the other. */
export function trendHref(current: TrendQuery, change: Partial<TrendQuery>): string {
  const next = { ...current, ...change };
  const query = new URLSearchParams();
  // Omitted at their defaults, so the default page has one URL rather than
  // several that look different and mean the same thing.
  if (next.slice && next.slice !== "all") query.set(SLICE_KEY, next.slice);
  if (next.day) query.set(DAY_KEY, next.day);
  const search = query.toString();
  return search ? `${TREND_PATH}?${search}` : TREND_PATH;
}

/** Which point is selected, or null for none.
 *
 * The snapping rule itself lives in `lib/day-snap` and is shared with the
 * composition page. The DEFAULT is this page's own and deliberately
 * different: composition shows the window's first point because it draws
 * two rings side by side, and this page shows no readout at all until a
 * point is picked. Sharing the default would silently change one of them.
 */
export function selectedPoint(days: string[], day: string | null): SnappedDay | null {
  if (day === null) return null;
  return snapDay(days, day, 0);
}

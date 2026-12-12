/**
 * The composition page's two switches, and the ONE place its URL is built.
 *
 * TWO keys, not one. A single key consumed by two things is a defect this
 * repository has shipped: on /positions the `account` key served both the
 * filter bar and the selected row, so opening a position also filtered the
 * table to its account -- chip lit, count dropped, and a "clear filter"
 * link nobody had asked for.
 */

import { snapDay, type SnappedDay } from "../../lib/day-snap";

export type Dim = "bucket" | "account";
export type Axis = "share" | "abs";

export const DIM_KEY = "dim";
export const AXIS_KEY = "axis";
export const DAY_KEY = "day";

/** This page's path, written once. A GET form's `action` builds a URL
 *  just as much as a template literal does -- that is precisely how the
 *  trades page grew a third exit nobody had counted. */
export const COMPOSITION_PATH = "/composition";

export interface CompositionView {
  dim: Dim;
  axis: Axis;
  /** As written in the URL, unvalidated. Which days exist is a fact
   *  about the fetched series, and this is read before the fetch.
   *  Required rather than optional: an omitted field is exactly how a
   *  link on this page would quietly stop carrying the day. */
  day: string | null;
}

type Raw = Record<string, string | string[] | undefined>;

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/** Parsed here rather than typed at the route, so a stale bookmark
 *  degrades to the default view instead of erroring. */
export function readComposition(params: Raw): CompositionView {
  const dim = one(params[DIM_KEY]);
  const axis = one(params[AXIS_KEY]);
  return {
    dim: dim === "account" ? "account" : "bucket",
    axis: axis === "abs" ? "abs" : "share",
    day: one(params[DAY_KEY]) ?? null,
  };
}

/** The current view with some of it changed. Every link on the page goes
 *  through here, so neither switch can drop the other. */
export function compositionHref(
  current: CompositionView,
  change: Partial<CompositionView>,
): string {
  const next = { ...current, ...change };
  const query = new URLSearchParams({ [DIM_KEY]: next.dim, [AXIS_KEY]: next.axis });
  // Omitted, never `day=`. An empty value is still a value, and it
  // would make "no day chosen" indistinguishable from "a day that
  // failed to parse" -- two states the page answers differently.
  if (next.day) query.set(DAY_KEY, next.day);
  return `${COMPOSITION_PATH}?${query}`;
}

export type ResolvedDay = SnappedDay;

/** Which point in the series to show.
 *
 * The rule lives in `lib/day-snap` because the trend page needs the same
 * one, and this repository has shipped a predicate with two implementations
 * before: `shares_held_at` had two, both green, and they disagreed.
 *
 * The DEFAULT stays here. It is the FIRST point, not the last: this page
 * draws the chosen day beside the latest one, so defaulting to the last
 * would put the same day on both sides and fill the difference column with
 * zeros -- a first screen with nothing on it. Starting at the window's
 * first point makes the default "year start versus latest", which is how
 * the rest of this console frames a year. The trend page defaults to no
 * selection at all, which is why the default is a parameter and not part
 * of the rule.
 */
export function resolveDay(days: string[], wanted: string | null): ResolvedDay | null {
  return snapDay(days, wanted, 0);
}

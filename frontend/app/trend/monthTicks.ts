/**
 * Where the month labels sit on the trend axis.
 *
 * Separate from the drawing, and pure, because it is the only part of this
 * chart with a rule elaborate enough to get quietly wrong -- and because
 * jsdom lays nothing out, so arithmetic tested directly is the only form
 * of coverage this can have.
 *
 * The axis is spaced by TRADING DAY INDEX, not by time. A tick therefore
 * marks the first day of a month that was actually drawn, which is not
 * generally the 1st: the month may open on a weekend, or on a day dropped
 * for want of a price. Anchoring to the calendar would put the label at a
 * position no point occupies.
 */


export interface MonthTick {
  /** Index into the points array, so the caller places it with the same
   *  formula it uses for the line itself. */
  index: number;
  label: string;
}

/** How many labels the axis will carry at most.
 *
 * ONE constant, not a per-width table. At the current span the candidates
 * thin to four labels at every width the app is used at, so a breakpoint
 * here would buy a second code path that only a browser could check -- and
 * measured at 390px the surviving labels sit 80px apart, which fits.
 */
export const TICK_LIMIT = 6;

export function monthTicks(
  // Only the day is read, so only the day is asked for. Taking a whole
  // `TrendPoint` would make every caller that builds a synthetic series
  // for the axis -- the composition stack and the ticker page both do --
  // invent figures it never looks at.
  points: { day: string }[],
  limit: number = TICK_LIMIT,
): MonthTick[] {
  // A candidate per month boundary. Starting at 1 is what drops the first
  // month, and it is done HERE rather than by filtering the result so that
  // the rule and its reason stay together: that label would land on the
  // left edge, on top of the 0% axis label, and the headline already
  // states the opening date.
  const candidates: MonthTick[] = [];
  for (let i = 1; i < points.length; i++) {
    const month = points[i].day.slice(0, 7);
    if (month !== points[i - 1].day.slice(0, 7)) {
      candidates.push({ index: i, label: `${Number(points[i].day.slice(5, 7))}月` });
    }
  }

  if (candidates.length <= limit) return candidates;

  // Thin by counting BACK from the last month, which is the one worth
  // keeping -- the page exists to answer "when did it pull away", and the
  // most recent boundary is the reader's anchor. Counting forward drops
  // it: eight candidates at step 2 keeps the 1st, 3rd, 5th and 7th and
  // loses the 8th.
  const step = Math.ceil(candidates.length / limit);
  return candidates.filter((_, i) => (candidates.length - 1 - i) % step === 0);
}

/**
 * Which point in a series a chosen date lands on.
 *
 * The rule -- "the last point at or before the date asked for" -- is shared
 * by the composition page and the trend page. The DEFAULT is not: those two
 * pages want different points when nothing is chosen, so the caller passes
 * its own. Moving the default in here would give one rule two meanings.
 *
 * Deliberately not phrased as "step backwards". That phrasing is wrong on
 * its own edge case: there is nothing behind the first day to step to.
 */

export interface SnappedDay {
  /** Position in the series. Handed out rather than re-derived from `day`,
   *  so two things reading the same choice cannot disagree about which
   *  point they are on. */
  index: number;
  /** The day actually being shown. */
  day: string;
  /** What was asked for, when that is not what is being shown -- and null
   *  otherwise, including for a default and for an unreadable value. A
   *  single truthy check drives the disclosure, rather than a comparison
   *  the caller could spell differently than this function does. */
  asked: string | null;
}

/** An ISO date that exists. Lexicographic order on `YYYY-MM-DD` IS
 *  chronological order, which is why the scan compares strings and never
 *  builds a Date to sort by. The one thing a string cannot tell you is
 *  whether the date is real -- `2026-99-99` sorts fine and does not exist. */
function isCalendarDay(raw: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return false;
  const parsed = new Date(`${raw}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(raw);
}

export function snapDay(
  days: string[],
  wanted: string | null,
  fallbackIndex: number,
): SnappedDay | null {
  if (days.length === 0) return null;

  // An unreadable date falls back WITHOUT claiming a snap. "2026-99-99 has
  // no quotes, showing 2026-06-10" describes something that did not happen.
  if (wanted === null || !isCalendarDay(wanted)) {
    const index = Math.min(Math.max(fallbackIndex, 0), days.length - 1);
    return { index, day: days[index], asked: null };
  }

  const exact = days.indexOf(wanted);
  if (exact >= 0) return { index: exact, day: days[exact], asked: null };

  let at = -1;
  for (let i = 0; i < days.length; i++) if (days[i] <= wanted) at = i;
  if (at < 0) {
    // Before the whole series. Still a snap, not a default: the caller DID
    // ask for a date and is not being shown it, which is exactly what the
    // disclosure says. Only an unreadable value is "no choice at all".
    const index = Math.min(Math.max(fallbackIndex, 0), days.length - 1);
    return { index, day: days[index], asked: wanted };
  }
  return { index: at, day: days[at], asked: wanted };
}

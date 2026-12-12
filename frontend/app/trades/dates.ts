/**
 * Date-range validation for the trades filter.
 *
 * The backend answers 400 for a malformed date or an inverted range, and in
 * a Server Component a 400 raises, which sends the whole page to error.tsx.
 * The URL is external input — someone hand-types it, or follows a stale
 * link — so a bad date has to drop the filter, not the page.
 *
 * The backend keeps its 400. It still has to hold the line for MCP callers
 * and for anyone hitting the API directly; this is the console declining to
 * ask a question it already knows is malformed.
 */

export interface Range {
  from?: string;
  to?: string;
  /** Why a supplied bound was dropped, phrased for the filter bar. */
  problem: string | null;
  /** Which ends were dropped. The filter bar reddens by field rather than
   *  by matching words in the sentence above. */
  dropped: { from?: true; to?: true };
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;

/**
 * True only for a date that exists.
 *
 * The round-trip is the whole check. `new Date("2026-02-30")` does not
 * throw — it rolls over to March 2nd — so parsing alone would accept a day
 * that is not in the month and shift the filter by two days without
 * telling anyone. Formatting it back and comparing catches the rollover.
 */
function isRealDate(value: string): boolean {
  if (!ISO.test(value)) return false;
  const d = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return false;
  return d.toISOString().slice(0, 10) === value;
}

export function validRange(from?: string, to?: string): Range {
  const fromOk = from === undefined || isRealDate(from);
  const toOk = to === undefined || isRealDate(to);

  if (!fromOk || !toOk) {
    const which = !fromOk && !toOk ? "「从」和「到」" : !fromOk ? "「从」" : "「到」";
    return {
      from: fromOk ? from : undefined,
      to: toOk ? to : undefined,
      problem: `${which}不是合法日期（YYYY-MM-DD），该条件已忽略`,
      dropped: { ...(fromOk ? {} : { from: true as const }), ...(toOk ? {} : { to: true as const }) },
    };
  }

  // Both ends are inclusive on the backend, so a single-day window is a
  // legal range rather than an inverted one.
  if (from !== undefined && to !== undefined && from > to) {
    // Both ends go: with the pair inverted there is no way to tell which
    // one the owner mistyped, and keeping either would silently apply a
    // half-range nobody asked for.
    return {
      from: undefined,
      to: undefined,
      problem: "起始日期晚于结束日期，该条件已忽略",
      dropped: { from: true, to: true },
    };
  }

  return { from, to, problem: null, dropped: {} };
}

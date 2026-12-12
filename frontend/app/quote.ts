import type { Position } from "@/lib/api";
import type { QuoteStamp } from "./ConsoleShell";

/**
 * The one quote stamp the sidebar shows, derived from a whole page of
 * positions whose quotes may be of different ages.
 *
 * Takes the NEWEST as_of and says how many positions are quoted older than
 * it. Partial refresh failures are the normal reason the ages differ, and
 * "refreshed today, 5 of them older" is a more honest summary than either
 * extreme on its own.
 */
export function quoteStamp(positions: Position[]): QuoteStamp {
  const quoted = positions.filter(
    (p): p is Position & { price_as_of: string; price_age_days: number } =>
      p.price_as_of !== null && p.price_age_days !== null,
  );
  if (quoted.length === 0) return { asOf: null, ageDays: null, olderCount: 0 };

  const newest = quoted.reduce((a, b) => (a.price_as_of >= b.price_as_of ? a : b));
  return {
    asOf: newest.price_as_of,
    ageDays: newest.price_age_days,
    // Positions, not distinct dates. "5 个更旧" answers "how much of what I
    // am looking at is behind", which is the question; the number of
    // distinct dates answers nothing anyone asked.
    olderCount: quoted.filter((p) => p.price_as_of !== newest.price_as_of).length,
  };
}

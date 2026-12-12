/**
 * Where a price sits relative to a cost basis, as a fraction.
 *
 * `null` means "no answer exists", and it is deliberately the ONLY way to
 * say so: every caller renders the same dash, so the four reasons a basis
 * can be unusable cannot drift into four different fallbacks. Returning 0
 * or Infinity instead would put a number on screen that reads as a fact.
 */
export function pctOf(
  current: number | null | undefined,
  basis: number | null | undefined,
): number | null {
  // `Number.isFinite`, not `!isNaN`: the latter lets Infinity through, and
  // an infinite basis would divide to 0 and render as a flat "+0.0%".
  if (!Number.isFinite(current) || !Number.isFinite(basis)) return null;
  // A zero basis is not a 100% gain, it is an unanswerable question.
  if (basis === 0) return null;
  return (current as number) / (basis as number) - 1;
}

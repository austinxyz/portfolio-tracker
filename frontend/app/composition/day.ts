/**
 * One day of the composition series, read the one way.
 *
 * The stacked chart and anything drawn for a single day both need "what was
 * this day worth in total". Two spellings of that sum would agree today and
 * drift the first time one of them learned about, say, a group to exclude --
 * and no test could catch the drift, because the natural assertion (one
 * total equals the other) compares a number with itself.
 *
 * So there is one function, and a test that counts the places allowed to do
 * this. The count is the guard; the sum is not.
 */

/** The day's total across every group present on it.
 *
 * A group absent from the map contributed nothing AND is not present at
 * zero, which is the invariant `group_daily` maintains on the server. That
 * makes this a plain fold: there is nothing to skip.
 */
export function dayTotal(groups: Record<string, number>): number {
  return Object.values(groups).reduce((a, b) => a + b, 0);
}

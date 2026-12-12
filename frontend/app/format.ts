/** Money and percentages, formatted the way the design source does. */

export function money(n: number): string {
  const sign = n < 0 ? "\u2212$" : "$";
  return (
    sign +
    Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

export function signed(n: number): string {
  return (
    (n >= 0 ? "+$" : "\u2212$") +
    Math.abs(n).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

export function pct(n: number): string {
  return (n >= 0 ? "+" : "\u2212") + Math.abs(n).toFixed(1) + "%";
}

/** What a cell shows when the backend had no quote.
 *
 * An em dash, never 0. Zero is a number the owner could act on; the absence
 * of a quote is not, and the two must not look alike. */
export const NO_VALUE = "\u2014";

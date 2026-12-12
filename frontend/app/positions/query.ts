import type { Position } from "@/lib/api";
import { guardOf } from "../guard";

export type GuardFilter = "all" | "flagged" | "unset";

export interface Filters {
  account?: string;
  q?: string;
  guard?: GuardFilter;
  /**
   * One of the seven bucket slugs, or the literal "none" for the positions
   * nobody has filed yet.
   *
   * "none" rather than an empty string: an empty query parameter is
   * indistinguishable from an absent one after a URL round trip, and
   * "show me what still needs filing" is the whole reason the unclassified
   * line on /buckets is a link.
   */
  bucket?: string;
}

/**
 * The three filters, combined with AND.
 *
 * Search matches the ticker only. Company names are not available from any
 * endpoint, so matching "on the name" would silently match nothing and look
 * like a broken search rather than an absent field.
 */
export function applyFilters(positions: Position[], f: Filters): Position[] {
  let out = positions;
  if (f.account) out = out.filter((p) => p.account === f.account);
  if (f.bucket === "none") out = out.filter((p) => p.bucket === null);
  else if (f.bucket) out = out.filter((p) => p.bucket === f.bucket);
  if (f.q?.trim()) {
    const q = f.q.trim().toLowerCase();
    out = out.filter((p) => p.ticker.toLowerCase().includes(q));
  }
  if (f.guard === "flagged") {
    out = out.filter((p) => {
      const g = guardOf(p);
      return g === "belowStop" || g === "nearStop";
    });
  }
  if (f.guard === "unset") out = out.filter((p) => guardOf(p) === "unset");
  return out;
}

/**
 * Largest first, unquoted last, ties broken by ticker.
 *
 * Every part of that is load-bearing for review rather than for the owner.
 * An unstable order makes a VISUAL DIFF meaningless — rows would move
 * between runs for reasons unrelated to the change being looked at. Sorting
 * unquoted positions last rather than as zero keeps them from sitting in
 * the middle of the table pretending to be worthless.
 */
export function sortPositions(positions: Position[]): Position[] {
  return [...positions].sort((a, b) => {
    const av = a.market_value;
    const bv = b.market_value;
    if (av === null && bv !== null) return 1;
    if (bv === null && av !== null) return -1;
    if (av !== null && bv !== null && av !== bv) return bv - av;
    return a.ticker.localeCompare(b.ticker);
  });
}

/** Accounts present in the data, for the filter segments. */
export function accountsOf(positions: Position[]): string[] {
  return [...new Set(positions.map((p) => p.account))].sort((a, b) =>
    a.localeCompare(b),
  );
}

/**
 * The position named in the URL, or null.
 *
 * Both halves are required because a ticker alone is not an identity here —
 * the same ticker can be held in two accounts, and the API never hands out
 * lot UUIDs, so (ticker, account) is what identifies a position.
 *
 * Null rather than a throw for a pair that does not exist. These come from
 * the URL, which is an external input; a mistyped link should collapse the
 * panel, not turn the page into an error screen.
 */
export function selectPosition(
  positions: Position[],
  ticker: string | undefined,
  account: string | undefined,
): Position | null {
  if (!ticker || !account) return null;
  return (
    positions.find((p) => p.ticker === ticker && p.account === account) ?? null
  );
}

const GUARDS: GuardFilter[] = ["all", "flagged", "unset"];

export interface Selection {
  ticker: string;
  account: string;
}

/**
 * Split the query string into the two independent things it carries.
 *
 * The filter's account is `acct`; the selection's is `account`. They must
 * not share a name: the selection needs an account because (ticker,
 * account) is what identifies a lot, and reading the same key for both
 * meant that opening a position silently filtered the table to its account
 * — chip lit, count dropped, a 清除筛选 link for a filter nobody applied.
 *
 * That was invisible to unit tests, which exercised selectPosition and
 * applyFilters separately and never the wiring between them.
 */
export function readQuery(sp: Record<string, string | string[] | undefined>): {
  filters: Filters;
  selection: Selection | null;
} {
  const one = (k: string): string | undefined => {
    const v = sp[k];
    return Array.isArray(v) ? v[0] : v;
  };
  const guard = one("guard");
  const ticker = one("ticker");
  const account = one("account");
  return {
    filters: {
      account: one("acct"),
      // `bucket`, and it shares a key with nothing. `acct` and `account`
      // are two keys precisely because one key consumed by both the filter
      // bar and the detail panel made clicking a position filter the table.
      bucket: one("bucket"),
      q: one("q"),
      guard: (GUARDS.includes(guard as GuardFilter) ? guard : "all") as GuardFilter,
    },
    selection: ticker && account ? { ticker, account } : null,
  };
}

/** The filter half of the query string, as URL params. */
function filterParams(f: Filters): URLSearchParams {
  const sp = new URLSearchParams();
  if (f.account) sp.set("acct", f.account);
  if (f.q) sp.set("q", f.q);
  if (f.guard && f.guard !== "all") sp.set("guard", f.guard);
  // "none" is a filter like any other -- it is the link the unclassified
  // line on /buckets points at, and dropping it is the same bug as
  // dropping a slug.
  if (f.bucket) sp.set("bucket", f.bucket);
  return sp;
}

function url(sp: URLSearchParams): string {
  const s = sp.toString();
  return s ? `/positions?${s}` : "/positions";
}

/**
 * Link to a position without disturbing the filters already applied.
 *
 * Row links used to carry only the selection, so filtering to an account
 * and then opening a row threw the filter away and the table quietly
 * refilled underneath the panel.
 */
export function selectHref(f: Filters, ticker: string, account: string): string {
  const sp = filterParams(f);
  sp.set("ticker", ticker);
  sp.set("account", account);
  return url(sp);
}

/** Close the panel and nothing else. */
export function closeHref(f: Filters): string {
  return url(filterParams(f));
}

/** Link to a ticker's own page, carrying the filters already applied.
 *
 * THE ONLY PLACE a `/ticker/` URL is constructed, and a test counts the
 * sites rather than asserting each one. The trades page shipped the other
 * shape: two known builders plus a GET form that rewrote the whole query
 * string from its own fields, so changing a date silently cleared the
 * bucket filter and neither builder's tests noticed.
 *
 * The filters ride as ordinary query parameters so the back link can hand
 * them straight back to /positions.
 */
export function tickerHref(f: Filters, ticker: string): string {
  const sp = filterParams(f);
  const s = sp.toString();
  const path = `/ticker/${encodeURIComponent(ticker)}`;
  return s ? `${path}?${s}` : path;
}

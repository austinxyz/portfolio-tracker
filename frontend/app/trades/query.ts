import { validRange } from "./dates";

/**
 * Reading the trades page's URL, and turning it into a request.
 *
 * Two jobs kept apart on purpose. `readTradeQuery` decides what the URL
 * legitimately asked for; `tradeRequest` renames `acct` to the API's
 * `account`. That rename is the only place the two vocabularies meet —
 * the URL says `acct` on both console pages because the positions page had
 * to (its `account` is taken by the selection), and one thing under two
 * names across two URLs is worse than a URL name that differs from the
 * API's.
 *
 * Anything the backend would answer 400 for is dropped here rather than
 * sent. In a Server Component a 400 raises and the page becomes
 * error.tsx — a typo in a hand-typed URL must not cost the page.
 */

export interface Dropped {
  action?: true;
  from?: true;
  to?: true;
  page?: true;
  per?: true;
}

/** The three page sizes the console offers.
 *
 * No "everything" option: that is the path paging exists to replace, and
 * putting it on screen makes the slow path one click away and permanent.
 */
export const PER_PAGE_OPTIONS = [50, 100, 200] as const;

export interface TradeQuery {
  action?: "buy" | "sell";
  /** URL spelling. `tradeRequest` maps it to the API's `account`. */
  acct?: string;
  from?: string;
  to?: string;
  /** Arrives only via a link from another page; there is no control. */
  ticker?: string;
  /** Which bucket the rows are narrowed to, or "none" for the unfiled.
   *  Consumed entirely in the page: the backend keys buckets on the ticker
   *  and has no way to filter trades by one. */
  bucket?: string;
  /** 1-based. Always set — the first page is a real answer, not an absence. */
  page: number;
  /** One of PER_PAGE_OPTIONS. Always set. */
  per: number;
}

const ACTIONS = ["buy", "sell"] as const;

export function readTradeQuery(sp: Record<string, string | string[] | undefined>): {
  query: TradeQuery;
  /** What was dropped and why, phrased for the filter bar. Null when the
   *  URL asked nothing impossible. */
  problem: string | null;
  /** Which controls to flag. Structural rather than derived from the
   *  sentence: a rejected direction used to redden the date boxes, which
   *  pointed the owner at a control that was fine. */
  dropped: Dropped;
} {
  const one = (k: string): string | undefined => {
    const v = sp[k];
    const s = Array.isArray(v) ? v[0] : v;
    return s === undefined || s === "" ? undefined : s;
  };

  const rawAction = one("action");
  // Case-sensitive, matching the backend: `BUY` is a 400 there, so it is a
  // dropped condition here rather than a silent lowercase.
  const action = ACTIONS.includes(rawAction as (typeof ACTIONS)[number])
    ? (rawAction as "buy" | "sell")
    : undefined;

  const range = validRange(one("from"), one("to"));

  // A page size outside the offered set is a DROPPED CONDITION, not a
  // larger page. Honouring `per=9999` would let a hand-typed URL walk
  // straight past the thing paging exists to do.
  // Page numbers are 1-based and whole. `0`, `-1` and `abc` are all the
  // same kind of wrong: a page that cannot exist. Out-of-RANGE (page 99 of
  // 3) cannot be judged here -- it needs the row count -- and is settled
  // where the slicing happens.
  const rawPage = one("page");
  const parsedPage = rawPage === undefined ? 1 : Number(rawPage);
  const page = Number.isInteger(parsedPage) && parsedPage >= 1 ? parsedPage : 1;
  const pageDropped = rawPage !== undefined && page !== parsedPage;

  const rawPer = one("per");
  const per = PER_PAGE_OPTIONS.find((p) => String(p) === rawPer);
  const perDropped = rawPer !== undefined && per === undefined;

  const problems = [
    rawAction !== undefined && action === undefined
      ? "方向只能是买入或卖出，该条件已忽略"
      : null,
    range.problem,
    perDropped
      ? `每页只能是 ${PER_PAGE_OPTIONS.join(" / ")}，已用 ${PER_PAGE_OPTIONS[0]}`
      : null,
    pageDropped ? "页码无效，已回到第 1 页" : null,
  ].filter((p): p is string => p !== null);

  const dropped: Dropped = {
    ...(rawAction !== undefined && action === undefined ? { action: true as const } : {}),
    ...range.dropped,
    ...(perDropped ? { per: true as const } : {}),
    ...(pageDropped ? { page: true as const } : {}),
  };

  return {
    query: {
      action,
      acct: one("acct"),
      from: range.from,
      to: range.to,
      ticker: one("ticker"),
      bucket: one("bucket"),
      page,
      per: per ?? PER_PAGE_OPTIONS[0],
    },
    problem: problems.length === 0 ? null : problems.join("；"),
    dropped,
  };
}

/** The filters handed to `fetchTrades`. Absent keys, never empty strings:
 *  `account=` filters to an account literally named "". */
export function tradeRequest(q: TradeQuery): {
  ticker?: string;
  account?: string;
  action?: string;
  from?: string;
  to?: string;
} {
  const out: Record<string, string> = {};
  if (q.ticker) out.ticker = q.ticker;
  if (q.acct) out.account = q.acct;
  if (q.action) out.action = q.action;
  if (q.from) out.from = q.from;
  if (q.to) out.to = q.to;
  return out;
}

/** A trades URL with one field changed and the rest carried through.
 *
 * `page` is deliberately NOT carried. Every link this builds is a filter
 * change, and a filter change that keeps its page number lands the reader
 * past the end of the new result set — on an empty table that reads as
 * "nothing matched" rather than as "you are on page 7 of 2".
 *
 * `per` IS carried: it is a preference about how much to show, not a
 * position in the results, and re-picking it after every filter change
 * would be its own annoyance.
 */
export function tradeHref(q: TradeQuery, patch: Partial<TradeQuery>): string {
  const next = { ...q, ...patch };
  const sp = new URLSearchParams();
  if (next.action) sp.set("action", next.action);
  if (next.acct) sp.set("acct", next.acct);
  if (next.from) sp.set("from", next.from);
  if (next.to) sp.set("to", next.to);
  if (next.ticker) sp.set("ticker", next.ticker);
  if (next.bucket) sp.set("bucket", next.bucket);
  if (next.per !== PER_PAGE_OPTIONS[0]) sp.set("per", String(next.per));
  const s = sp.toString();
  return s ? `/trades?${s}` : "/trades";
}

import Link from "next/link";

import { AccountSegment } from "../AccountSegment";
import type { BucketOption } from "./buckets";
import { PER_PAGE_OPTIONS, tradeHref, type Dropped, type TradeQuery } from "./query";
import { yearOf, yearRange } from "./years";

/**
 * The trades filter bar. Every control is a link or a GET form, so the
 * page stays a Server Component and the state stays in the URL.
 *
 * The direction chips carry no counts. The design source shows
 * "全部 128 · 买入 96 · 卖出 32", but with direction served by the backend
 * those numbers are not in hand: the response has already been filtered by
 * direction, and producing the other two would take a query each, under
 * whatever account and date filters are also active. The bar shows the
 * current result count instead.
 *
 * Dates are two text boxes rather than <input type="date">. The native
 * control brings a calendar and a per-browser look that does not match the
 * rest of the console, and it does not remove the validation: a URL can be
 * hand-typed past any control, so the checks in dates.ts have to exist
 * regardless.
 */

const DIRECTIONS = [
  { value: undefined, label: "全部" },
  { value: "buy" as const, label: "买入" },
  { value: "sell" as const, label: "卖出" },
];

const chip = (on: boolean) =>
  "inline-flex h-[30px] flex-none items-center rounded-md px-[11px] text-[12.5px] " +
  (on ? "bg-surface font-medium text-ink shadow-sm" : "text-muted");

/**
 * The conditions every GET form on this bar has to carry, in one place.
 *
 * A form rewrites the whole query string from its own fields, so anything
 * without an input here is silently dropped. Last round three such exits
 * were enumerated by hand and one of them -- the date form -- was missing
 * two conditions, while both tests of the other two stayed green. One
 * implementation is the fix for that class of bug, not a tidier list.
 *
 * `page` is deliberately absent: submitting a form is a filter change, and
 * a filter change that keeps its page lands past the end of the result.
 */
function CarriedFields({ query, except }: { query: TradeQuery; except?: "ticker" }) {
  return (
    <>
      {query.action && <input type="hidden" name="action" value={query.action} />}
      {query.acct && <input type="hidden" name="acct" value={query.acct} />}
      {query.bucket && <input type="hidden" name="bucket" value={query.bucket} />}
      {except !== "ticker" && query.ticker && (
        <input type="hidden" name="ticker" value={query.ticker} />
      )}
      {query.per !== PER_PAGE_OPTIONS[0] && (
        <input type="hidden" name="per" value={String(query.per)} />
      )}
    </>
  );
}

export function TradeFilters({
  query,
  accounts,
  accountCounts,
  shown,
  problem,
  dropped,
  buckets = [],
  years = [],
}: {
  /** Years the ledger touches, newest first. Empty renders no year control. */
  years?: number[];
  /** Which buckets the ledger in hand actually touches. Empty means the bar
   *  renders no bucket control -- a lone "全部" chip is a control that
   *  cannot do anything. */
  buckets?: BucketOption[];
  query: TradeQuery;
  accounts: string[];
  accountCounts: Record<string, number>;
  /** Rows in the current result. The only count the bar can honestly show. */
  shown: number;
  /** What the URL asked for that was dropped, already phrased. */
  problem: string | null;
  /** Which controls the sentence is about. */
  dropped?: Dropped;
}) {
  // Flagged per field. One shared "is there a problem" flag reddened both
  // date boxes for a rejected direction, sending the owner to a control
  // that was never wrong.
  const box = (bad?: true) =>
    "h-9 w-[124px] rounded-lg bg-surface px-2.5 text-[12.5px] text-ink " +
    "outline-none max-md:w-full border " +
    (bad ? "border-loss" : "border-hair");

  return (
    <div className="flex flex-none flex-col gap-2 border-b border-hair bg-surface px-[22px] py-[11px] max-md:px-3">
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="flex flex-none items-center rounded-lg border border-hair bg-page p-0.5">
          {DIRECTIONS.map((d) => {
            const on = query.action === d.value;
            return (
              <Link
                key={d.label}
                data-direction-chip
                href={tradeHref(query, { action: d.value })}
                aria-current={on ? true : undefined}
                className={chip(on)}
              >
                {d.label}
              </Link>
            );
          })}
        </div>

        <AccountSegment
          basePath="/trades"
          accounts={accounts}
          counts={accountCounts}
          total={shown}
          active={query.acct}
          // The second exit for filter links, alongside tradeHref. `page`
          // is absent for the same reason it is absent there — switching
          // account is a filter change, and keeping the page number lands
          // the reader past the end of the new result set. `bucket` and
          // `per` ARE carried: dropping them would silently clear a filter
          // the reader can still see selected.
          carry={{
            action: query.action,
            from: query.from,
            to: query.to,
            ticker: query.ticker,
            bucket: query.bucket,
            per: query.per === PER_PAGE_OPTIONS[0] ? undefined : String(query.per),
          }}
        />

        {/* A GET form, so submitting rewrites the URL the same way the
            links do and the page re-fetches on the server.

            It is the THIRD place that builds a filter URL, after tradeHref
            and AccountSegment's carry — and unlike them it rewrites the
            whole query string from its own fields, so anything without a
            hidden input here is silently dropped. `page` is absent for the
            same reason it is absent from the other two. */}
        <form action="/trades" className="flex flex-none items-center gap-1.5 max-md:w-full">
          <CarriedFields query={query} />
          <input
            name="from"
            defaultValue={query.from ?? ""}
            placeholder="YYYY-MM-DD"
            aria-label="从"
            className={box(dropped?.from)}
          />
          <span className="text-[12px] text-muted2">到</span>
          <input
            name="to"
            defaultValue={query.to ?? ""}
            placeholder="YYYY-MM-DD"
            aria-label="到"
            className={box(dropped?.to)}
          />
        </form>

        {/* The search box. A GET form like the dates, for the same reason:
            this page is a Server Component and every control on it writes
            the URL rather than component state. */}
        <form action="/trades" className="relative flex-none max-md:w-full">
          <CarriedFields query={query} except="ticker" />
          {query.from && <input type="hidden" name="from" value={query.from} />}
          {query.to && <input type="hidden" name="to" value={query.to} />}
          <input
            name="ticker"
            defaultValue={query.ticker ?? ""}
            placeholder="搜索代码"
            aria-label="搜索代码"
            className="h-[30px] w-[150px] rounded-lg border border-hair bg-surface px-2.5 text-[12.5px] text-ink outline-none max-md:w-full"
          />
        </form>

        <div className="ml-auto flex items-center gap-2.5">
          <span className="font-mono text-[11px] tracking-[.08em] text-muted2">
            按日期倒序
          </span>
          <span data-result-count className="font-mono text-xs text-muted">
            {shown} 条
          </span>
        </div>
      </div>

      {years.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-mono text-[11px] tracking-[.08em] text-muted2">年份</span>
          {[null, ...years].map((y) => {
            // Selected state is READ BACK off the range, never stored
            // separately: a year is a range here, and a range that is not
            // exactly one year selects nothing.
            const current = yearOf(query);
            const on = y === null ? current === null && !query.from && !query.to : current === y;
            const patch = y === null ? { from: undefined, to: undefined } : yearRange(y);
            return (
              <Link
                key={y ?? "all"}
                data-testid={`year-chip-${y ?? "all"}`}
                href={tradeHref(query, patch)}
                aria-current={on ? "page" : undefined}
                className={
                  "inline-flex h-[28px] flex-none items-center rounded-lg border px-[10px] text-[12.5px] " +
                  (on
                    ? "border-brand bg-sel font-medium text-gain"
                    : "border-hair bg-surface text-muted")
                }
              >
                {y ?? "全部"}
              </Link>
            );
          })}
        </div>
      )}

      {buckets.length > 0 && (
        // A second row, matching the design source: direction and account
        // are segments above, the bucket is a chip group below.
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-mono text-[11px] tracking-[.08em] text-muted2">桶</span>
          {[{ value: undefined, label: "全部", count: null }, ...buckets].map((b) => {
            const on = query.bucket === b.value;
            return (
              <Link
                key={b.value ?? "all"}
                data-testid={`bucket-chip-${b.value ?? "all"}`}
                href={tradeHref(query, { bucket: b.value })}
                aria-current={on ? "page" : undefined}
                className={
                  "inline-flex h-[28px] flex-none items-center rounded-lg border px-[10px] text-[12.5px] " +
                  (on
                    ? "border-brand bg-sel font-medium text-gain"
                    : "border-hair bg-surface text-muted")
                }
              >
                {b.label}
                {b.count !== null && (
                  <span className="ml-1.5 font-mono text-[11px] text-muted2">{b.count}</span>
                )}
              </Link>
            );
          })}
        </div>
      )}

      {problem && (
        <div data-filter-problem className="text-[11.5px] text-loss">
          {problem}
        </div>
      )}
    </div>
  );
}

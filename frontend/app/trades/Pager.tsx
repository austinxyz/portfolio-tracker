import Link from "next/link";

import { PER_PAGE_OPTIONS, tradeHref, type TradeQuery } from "./query";
import type { RowView } from "./rows";

/**
 * The bar under the ledger: which rows these are, how many per page, and
 * the way to the next ones.
 *
 * The range sentence is not decoration. Page numbers alone leave the reader
 * unable to tell fifty-of-fifty from fifty-of-a-hundred-and-twenty-eight,
 * which is the one question a pager exists to answer.
 *
 * Steps that would leave the range render as inert spans rather than
 * disappearing: a control that vanishes shifts every other control
 * sideways as you page, and the row of numbers is a click target.
 *
 * Links, not buttons — the page is a Server Component and its state lives
 * in the URL, so a page is shareable and the back button works.
 */

/** A page link. Unlike every other link on this page, these DO carry the
 *  page: they are movement within a result set, not a change to it. */
function pageHref(query: TradeQuery, page: number): string {
  const base = tradeHref(query, {});
  if (page === 1) return base;
  const [path, search] = base.split("?");
  const sp = new URLSearchParams(search);
  sp.set("page", String(page));
  return `${path}?${sp.toString()}`;
}

const cell =
  "inline-flex h-[28px] min-w-[28px] items-center justify-center rounded-md border px-[9px] font-mono text-[12px]";
const idle = `${cell} border-hair bg-surface text-muted hover:text-ink`;
const on = `${cell} border-brand bg-sel font-medium text-gain`;
const off = `${cell} border-hair2 bg-surface2 text-muted2`;

/** The page numbers to show: first, last, and a window around the current
 *  one, with gaps marked.
 *
 * Every page number is fine at three and overflows a phone at forty — and
 * forty is what this spec's own threshold produces (2000 rows, fifty to a
 * page). First and last stay in the list so "go to the end" is one click
 * rather than a walk.
 */
function pageWindow(total: number, current: number): (number | "gap")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);

  const near = [current - 1, current, current + 1].filter((n) => n > 1 && n < total);
  const shown = [1, ...near, total];

  const out: (number | "gap")[] = [];
  for (const [i, n] of shown.entries()) {
    if (i > 0 && n - (shown[i - 1] as number) > 1) out.push("gap");
    out.push(n);
  }
  return out;
}

export function Pager({ view, query }: { view: RowView; query: TradeQuery }) {
  const pages = pageWindow(view.pages, view.page);

  return (
    <div className="flex flex-none flex-wrap items-center gap-2.5 border-t border-hair bg-surface px-[22px] py-[9px] max-md:px-4">
      <span data-testid="page-range" className="font-mono text-[12px] text-muted">
        {view.label}
      </span>

      <div className="ml-auto flex items-center gap-1.5 max-md:ml-0">
        <span className="font-mono text-[11px] tracking-[.08em] text-muted2">每页</span>
        {PER_PAGE_OPTIONS.map((per) => (
          <Link
            key={per}
            data-testid={`per-${per}`}
            href={tradeHref(query, { per })}
            aria-current={per === query.per ? "page" : undefined}
            className={per === query.per ? on : idle}
          >
            {per}
          </Link>
        ))}
      </div>

      <div className="flex items-center gap-1.5 border-l border-hair pl-2.5 max-md:border-l-0 max-md:pl-0">
        {view.page > 1 ? (
          <Link data-testid="page-prev" href={pageHref(query, view.page - 1)} className={idle}>
            上一页
          </Link>
        ) : (
          <span data-testid="page-prev" className={off}>
            上一页
          </span>
        )}

        {pages.map((n, i) =>
          n === "gap" ? (
            <span
              key={`gap-${i}`}
              data-testid="page-gap"
              aria-hidden
              className="px-1 font-mono text-[12px] text-muted2"
            >
              …
            </span>
          ) : (
            <Link
              key={n}
              data-testid={`page-n-${n}`}
              href={pageHref(query, n)}
              aria-current={n === view.page ? "page" : undefined}
              className={n === view.page ? on : idle}
            >
              {n}
            </Link>
          ),
        )}

        {view.page < view.pages ? (
          <Link data-testid="page-next" href={pageHref(query, view.page + 1)} className={idle}>
            下一页
          </Link>
        ) : (
          <span data-testid="page-next" className={off}>
            下一页
          </span>
        )}
      </div>
    </div>
  );
}

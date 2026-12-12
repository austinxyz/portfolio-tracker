import Link from "next/link";
import type { ReactNode } from "react";

import { QuoteStampLine } from "./positions/QuoteStampLine";

/**
 * The console's frame: dark sidebar on the left, page header and content
 * on the right.
 *
 * Rendered by each page rather than by the root layout, for two reasons
 * that point the same way:
 *
 * 1. It needs data — the quote stamp and the position count — and the root
 *    layout must not fetch. Next's error boundary does not wrap the layout
 *    in its own segment, and there is no global-error.tsx, so a throw there
 *    during a cold start would bypass the retry screen entirely.
 * 2. error.tsx and loading.tsx arrive as the root layout's `children`
 *    (layout.md:58). A sidebar in the layout would sit beside those
 *    full-page screens and squeeze them into 216px less than they were
 *    designed for.
 *
 * The cost is that the sidebar re-renders on navigation instead of
 * persisting. With four destinations that is still not worth engineering
 * around -- each page is a server round trip regardless.
 */

export interface QuoteStamp {
  /** The most recent as_of across the positions on screen. */
  asOf: string | null;
  /** Age of that most recent quote, in calendar days. */
  ageDays: number | null;
  /** How many positions are quoted older than that. */
  olderCount: number;
}

/**
 * The four destinations, in the design source's order.
 *
 * `count` names which of the shell's props badges the entry. 交易 has
 * none deliberately: producing the ledger's size on the other three pages
 * would mean running an unbounded query for a badge, and the trades page
 * itself holds only the filtered count -- so `?action=buy` would badge
 * "交易 5" beside a header that says otherwise. A number that moves with
 * an unrelated filter is worse than no number.
 */
const NAV = [
  { key: "overview", href: "/", label: "总览", count: undefined },
  { key: "accounts", href: "/accounts", label: "账户", count: "accounts" },
  // Between accounts and positions: both group the same holdings, so they
  // read together. The count is buckets that HOLD something, not seven --
  // an empty bucket is not a thing the owner has.
  { key: "buckets", href: "/buckets", label: "桶", count: "buckets" },
  { key: "positions", href: "/positions", label: "持仓", count: "positions" },
  { key: "trades", href: "/trades", label: "交易", count: undefined },
  // Last, and countless: the others answer "what do I hold", this one
  // answers "how has it done", which is not a quantity of anything.
  { key: "trend", href: "/trend", label: "趋势", count: undefined },
  // Beside trend, not among the "what do I hold" pages: this one answers
  // "how did the split move", which is a shape over time rather than a
  // quantity. Countless for the same reason.
  { key: "composition", href: "/composition", label: "构成", count: undefined },
] as const;

/** The `$` badge and the product name. One component because it appears in
 *  both the sidebar and the narrow layout's top bar. */
function Wordmark() {
  return (
    <div data-wordmark className="flex items-center gap-2">
      <div className="flex size-5 flex-none items-center justify-center rounded-[5px] bg-brand font-mono text-[11px] font-semibold text-white">
        $
      </div>
      <div className="text-sm font-semibold tracking-[.02em] text-nav-fg">
        Positions
      </div>
    </div>
  );
}

function NavLink({
  href,
  label,
  count,
  active,
}: {
  href: string;
  label: string;
  count?: number;
  active: boolean;
}) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={
        "flex h-[34px] w-full items-center justify-between gap-2 rounded-lg px-2.5 text-[13px] " +
        (active
          ? "bg-nav-line font-medium text-nav-fg"
          : "font-normal text-nav-muted")
      }
    >
      <span className="truncate">{label}</span>
      {count !== undefined && (
        <span
          className={
            "font-mono text-[10.5px] " + (active ? "text-nav-muted" : "text-nav-dim")
          }
        >
          {count}
        </span>
      )}
    </Link>
  );
}

export function ConsoleShell({
  active,
  positionCount,
  accountCount,
  bucketCount,
  stamp,
  title,
  count,
  subtitle,
  children,
}: {
  active: "overview" | "positions" | "accounts" | "buckets" | "trades" | "trend" | "composition";
  positionCount: number;
  bucketCount?: number;
  /** Required rather than optional: a page that forgot it would silently
   *  drop the badge, and tsc catching that is the whole point. */
  accountCount: number;
  stamp: QuoteStamp;
  title: string;
  count: string;
  subtitle: string;
  children: ReactNode;
}) {
  const countFor = (which: "accounts" | "positions" | "buckets" | undefined) =>
    which === "accounts"
      ? accountCount
      : which === "positions"
        ? positionCount
        : which === "buckets"
          ? bucketCount
          : undefined;

  return (
    <div className="flex min-h-screen bg-page max-md:flex-col">
      {/* The 216px sidebar cannot exist at 390. Hiding it alone would
          leave a phone with no way to reach any other page, so the same
          three things -- wordmark, all four destinations, quote stamp --
          collapse into a bar across the top, on the same dark surface. */}
      <div
        data-topbar
        className="flex-none border-b border-nav-edge bg-nav px-3.5 py-2.5 md:hidden"
      >
        <div className="flex items-center justify-between gap-2.5">
          <Wordmark />
          <QuoteStampLine stamp={stamp} compact />
        </div>
        {/* Four entries and two counts DO fit on one row at both 390 and
            320 (measured: 362 and 292 against those viewports). The
            overflow rule is what keeps that true if a label or a count
            grows: with `flex-none` the links hold their width and the bar
            scrolls, instead of wrapping and costing every phone a row of
            vertical space above the content. Verified by shrinking to
            240, where the bar does scroll and stays one row high. */}
        <nav
          aria-label="主导航（窄屏）"
          className="mt-2 flex gap-1.5 overflow-x-auto"
        >
          {NAV.map((n) => (
            <Link
              key={n.key}
              href={n.href}
              aria-current={active === n.key ? "page" : undefined}
              className={
                "flex h-7 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg px-[11px] text-[12.5px] " +
                (active === n.key
                  ? "bg-nav-line font-medium text-nav-fg"
                  : "text-nav-muted")
              }
            >
              {n.label}
              {countFor(n.count) !== undefined && (
                <span className="font-mono text-[10.5px] text-nav-dim">
                  {countFor(n.count)}
                </span>
              )}
            </Link>
          ))}
        </nav>
      </div>

      <aside className="flex w-[216px] flex-none flex-col border-r border-nav-edge bg-nav text-nav-muted max-md:hidden">
        <div className="flex flex-col gap-[3px] border-b border-nav-line px-4 pb-4 pt-[18px]">
          <Wordmark />
          <div className="pl-7 font-mono text-[10.5px] tracking-[.02em] text-muted">
            READ-ONLY CONSOLE
          </div>
        </div>

        <nav aria-label="主导航" className="flex min-h-0 flex-1 flex-col gap-0.5 p-2">
          {NAV.map((n) => (
            <NavLink
              key={n.key}
              href={n.href}
              label={n.label}
              count={countFor(n.count)}
              active={active === n.key}
            />
          ))}
          <div className="mx-2 mb-1.5 mt-3.5 font-mono text-[10px] tracking-[.12em] text-nav-dim">
            写操作
          </div>
          <p className="px-2.5 text-[11.5px] leading-relaxed text-muted">
            建仓、改 stop/target、记交易都在 Claude skill 里经 MCP 完成，本界面只读。
          </p>
        </nav>

        <QuoteStampLine stamp={stamp} />
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        <div className="flex-none border-b border-hair bg-surface px-[22px] pb-[13px] pt-3.5">
          <h1 className="text-[19px] font-semibold tracking-[-.01em]">
            {title}
            <span className="ml-2 font-mono text-xs text-muted">{count}</span>
          </h1>
          <p className="mt-[3px] text-[12.5px] text-muted">{subtitle}</p>
        </div>
        {children}
      </main>
    </div>
  );
}

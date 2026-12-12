import {
  fetchAccounts,
  fetchAnnualPerformance,
  fetchPortfolioSummary,
  fetchPositions,
} from "@/lib/api";
import { ConsoleShell } from "./ConsoleShell";
import { SummaryCards } from "./overview/SummaryCards";
import { TopLine } from "./overview/TopLine";
import { OverviewBody } from "./overview/OverviewBody";
import { quoteStamp } from "./quote";

// Positions are live, DB-backed data — never prerender this route at build
// time (the backend isn't reachable during `next build`, and stale static
// output would be actively misleading for a portfolio page).
export const dynamic = "force-dynamic";

/** Today, as the price table spells it.
 *
 * Read here rather than inside the stamp so the stamp stays a pure function
 * of its props and its stale branch is reachable from a test. The backend
 * deliberately reports how old a quote is without judging it, so this is the
 * only place a clock enters the day figures at all.
 */
function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export default async function OverviewPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  // `dist`, not `bucket` and not `account`: those two are the buckets page's
  // and the accounts page's selection keys, and this console has already
  // shipped one bug where two features read the same query key.
  const raw = params.dist;
  const dist = (Array.isArray(raw) ? raw[0] : raw) === "bucket" ? "bucket" : "account";

  // Concurrent. These were sequential, on the reasoning that two requests
  // to a sleeping backend would each burn the timeout -- which is backwards:
  // concurrent requests queue behind the same cold start and finish
  // together, while sequential pays the cold start and then waits again.
  //
  // The duplicated work behind them is left alone deliberately. The summary
  // endpoint re-derives the positions internally AND writes the day's
  // snapshot as a side effect, so computing the totals here instead would
  // quietly stop those snapshots being written.
  // The account count is read from GET /api/accounts rather than derived
  // by grouping positions: an account holding nothing produces no position
  // rows, so a derived count would sit one below what the accounts page
  // lists. The endpoint is a single aggregate query with no price lookups.
  // Concurrent, including the annual one. Sequential would pay the cold
  // start and then wait again; concurrent requests queue behind the same
  // cold start and finish together.
  //
  // fetchAnnualPerformance resolves to an Error instead of throwing: it can
  // legitimately refuse (409) when a lot held at the start of the year has
  // no baseline, and a throw here would take the whole page to error.tsx
  // along with three cards that have nothing to do with the year-start mark.
  const [summary, positions, accounts, annual] = await Promise.all([
    fetchPortfolioSummary(),
    fetchPositions(),
    fetchAccounts(),
    fetchAnnualPerformance(),
  ]);

  return (
    <ConsoleShell
      active="overview"
      positionCount={positions.length}
      accountCount={accounts.length}
      stamp={quoteStamp(positions)}
      title="总览"
      count={`${positions.length} 个持仓`}
      subtitle="组合当前状态。数字来自最近一次报价拉取，写操作不在这里发生。"
    >
      <div className="min-h-0 flex-1 overflow-auto p-[18px_22px] max-md:p-4">
        <TopLine positions={positions} />
        <SummaryCards
          summary={summary}
          positionCount={positions.length}
          annual={annual}
          today={todayIso()}
        />
        {/* The ring's legend and the per-account bars are one list now:
            they answered the same question about the same money, and the
            design source listed every account twice inside one card.

            The alerts sit beside it, and only take a column when they have
            something to say -- see OverviewBody. */}
        <OverviewBody positions={positions} mode={dist} />
      </div>
    </ConsoleShell>
  );
}

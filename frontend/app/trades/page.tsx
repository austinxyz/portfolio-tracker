import { fetchAccounts, fetchPositions } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { bucketMap, bucketOptions } from "./buckets";
import { loadTrades } from "./data";
import { Pager } from "./Pager";
import { visibleRows } from "./rows";
import { ledgerYears } from "./years";
import { TradeFilters } from "./TradeFilters";
import { TradesTable } from "./TradesTable";

/**
 * The trade ledger.
 *
 * The first place in the console that shows all 128 records at once —
 * until now they were reachable only one position at a time, through the
 * positions detail panel.
 *
 * Most filters are served by the backend, so changing one is a round trip,
 * matching the positions page rather than introducing a second model. The
 * bucket condition is the exception — buckets are keyed on the ticker and
 * the backend has no way to filter trades by one.
 *
 * The ledger is paged HERE, not by the endpoint: the whole thing still
 * comes over the wire and the slice happens after the bucket filter. The
 * request stays unbounded and the threshold that changes that decision is
 * written into the spec (2000 rows or 500KB), because an unbounded query
 * gets slower with nothing to raise an alarm.
 *
 * Positions are fetched alongside for the account list and the quote
 * stamp, concurrently rather than in sequence: on a cold instance both
 * queue behind the same wake-up, so serialising only adds a round trip.
 */

export const dynamic = "force-dynamic";

export default async function TradesPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;

  // The account count is read from GET /api/accounts rather than derived
  // by grouping positions: an account holding nothing produces no position
  // rows, so a derived count would sit one below what the accounts page
  // lists. The endpoint is a single aggregate query with no price lookups.
  // status=all, because the bucket map has to cover every ticker in the
  // ledger and a ticker sold to zero has no active lot -- its rows would
  // come back unfiled for a ticker that is filed perfectly well. ONE
  // request still: two would each pay the cold start on a sleeping backend.
  const [{ trades, query, problem, dropped }, positions, accountList] = await Promise.all([
    loadTrades(sp),
    fetchPositions({ status: "all" }),
    fetchAccounts(),
  ]);

  // Everything that answers "what do I hold" narrows back to the active
  // lots. Counting closed ones would inflate every account chip, and the
  // quote stamp would age itself on lots nobody holds.
  const active = positions.filter((p) => p.status === "active");

  // The accounts the owner actually holds something in. Derived from
  // positions rather than from the trades on screen, so filtering to one
  // account does not make the other chips disappear.
  const accountCounts: Record<string, number> = {};
  for (const p of active) accountCounts[p.account] = (accountCounts[p.account] ?? 0) + 1;
  const accounts = Object.keys(accountCounts).sort();

  // backend filters -> bucket -> slice. The slice is last; anywhere earlier
  // and the page length starts depending on the bucket condition.
  const map = bucketMap(positions);
  const view = visibleRows(trades, map, query);
  // Derived from the ledger before the bucket condition narrows it, so
  // picking one bucket does not make the others disappear -- the same rule
  // the account chips already follow.
  const buckets = bucketOptions(trades, map);
  // Derived from the ledger in hand for the same reason the bucket chips are:
  // a hard-coded list loses a year every New Year's Day with nothing to
  // raise a hand. Taken before the bucket condition narrows anything.
  const years = ledgerYears(trades);

  const anyFilter =
    query.action !== undefined ||
    query.acct !== undefined ||
    query.from !== undefined ||
    query.to !== undefined ||
    query.ticker !== undefined ||
    query.bucket !== undefined;

  return (
    <ConsoleShell
      active="trades"
      positionCount={active.length}
      accountCount={accountList.length}
      stamp={quoteStamp(active)}
      title="交易"
      count={`${view.total} 笔`}
      subtitle="全部 BUY / SELL 流水，按时间倒序。点一行跳到对应持仓。"
    >
      <TradeFilters
        query={query}
        accounts={accounts}
        accountCounts={accountCounts}
        shown={view.total}
        problem={[problem, view.problem].filter(Boolean).join("；") || null}
        dropped={dropped}
        buckets={buckets}
        years={years}
      />
      <div className="min-h-0 flex-1 overflow-auto bg-surface">
        <TradesTable trades={view.rows} filtered={anyFilter} />
      </div>
      <Pager view={view} query={query} />
    </ConsoleShell>
  );
}

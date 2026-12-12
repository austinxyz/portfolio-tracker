import { Suspense } from "react";

import { fetchAccounts, fetchPositions } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { bucketsOf } from "../buckets/summary";
import { Filters } from "./Filters";
import { positionsSubtitle } from "./subtitle";
import { DetailPanel, DetailPanelSkeleton } from "./DetailPanel";
import { PositionsTable } from "./PositionsTable";
import {
  accountsOf,
  applyFilters,
  readQuery,
  selectPosition,
  sortPositions,
} from "./query";

export const dynamic = "force-dynamic";

export default async function PositionsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { filters, selection } = readQuery(await searchParams);

  // The account count is read from GET /api/accounts rather than derived
  // by grouping positions: an account holding nothing produces no position
  // rows, so a derived count would sit one below what the accounts page
  // lists. The endpoint is a single aggregate query with no price lookups.
  const [all, accounts] = await Promise.all([fetchPositions(), fetchAccounts()]);
  const rows = sortPositions(applyFilters(all, filters));

  // A pair that matches nothing simply leaves the panel closed. These come
  // from the URL, so a mistyped link must not become an error page.
  const selected = selectPosition(all, selection?.ticker, selection?.account);
  const counts: Record<string, number> = {};
  for (const p of all) counts[p.account] = (counts[p.account] ?? 0) + 1;
  // Over `all`, not `rows`: a filter bar whose counts reflect the filter
  // already applied cannot tell you what picking something else would give.
  const {
    buckets,
    counts: bucketCounts,
    unclassified,
  } = bucketsOf(all);

  return (
    <ConsoleShell
      active="positions"
      positionCount={all.length}
      accountCount={accounts.length}
      stamp={quoteStamp(all)}
      title="持仓"
      count={`${all.length} 个持仓`}
      subtitle={positionsSubtitle(all)}
    >
      <Filters
        params={filters}
        accounts={accountsOf(all)}
        counts={counts}
        buckets={buckets}
        bucketCounts={bucketCounts}
        unclassified={unclassified}
        shown={rows.length}
        total={all.length}
      />
      <div className="flex min-h-0 flex-1 overflow-hidden max-md:flex-col max-md:overflow-auto">
        <div className="min-w-0 flex-1 overflow-auto bg-surface max-md:flex-none">
          <PositionsTable
            positions={rows}
            narrow={selected !== null}
            selected={
              selected ? { ticker: selected.ticker, account: selected.account } : undefined
            }
            filtered={rows.length === 0 && all.length > 0}
            totalCount={all.length}
            filters={filters}
          />
        </div>
        {selected && (
          // Keyed on the selection so switching rows shows the skeleton
          // rather than the previous position's numbers, which would read
          // as the wrong data rather than as loading.
          <Suspense
            key={`${selected.ticker}|${selected.account}`}
            fallback={<DetailPanelSkeleton />}
          >
            <DetailPanel position={selected} filters={filters} />
          </Suspense>
        )}
      </div>
    </ConsoleShell>
  );
}

import Link from "next/link";

import { fetchAccounts, fetchPositions, fetchTickerHistory } from "@/lib/api";
import { accountRing } from "../../accounts/money";
import { ConsoleShell } from "../../ConsoleShell";
import { quoteStamp } from "../../quote";
import { TickerView } from "../TickerView";

/**
 * One ticker: its prices, my fills, and a year-to-date basis line.
 *
 * `force-dynamic`, and deliberately NO `revalidate`. A revalidate value
 * makes Next pre-render this route at build time, and the server-side
 * fetches below really do go out during the build -- a deploy would fail
 * whenever the backend happened to be asleep.
 *
 * No sidebar entry: the page is meaningless without a ticker, so it is
 * reached only from the positions table. `active` stays on 位置 so the
 * reader can see where they came from.
 */

export const dynamic = "force-dynamic";

export default async function TickerPage({
  params,
  searchParams,
}: {
  params: Promise<{ ticker: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { ticker } = await params;
  const query = await searchParams;

  // Positions are fetched for TWO reasons, and the second is the subtle
  // one: the account colour map must be built from the same candidate set
  // every other surface uses. `ringSegments` assigns colour by rank, so
  // deriving it from this ticker's own lots would give an account a colour
  // the accounts page does not -- a defect this console has shipped once.
  const [history, accounts, positions] = await Promise.all([
    fetchTickerHistory(ticker),
    fetchAccounts(),
    fetchPositions(),
  ]);

  // Whatever the positions page was showing when the reader left it, so
  // the way back does not silently drop their filters.
  const back = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (typeof value === "string") back.set(key, value);
  }
  const backHref = back.size ? `/positions?${back}` : "/positions";

  return (
    <ConsoleShell
      active="positions"
      positionCount={positions.length}
      accountCount={accounts.length}
      stamp={quoteStamp(positions)}
      title={history.ticker}
      count={`${history.fills.length} 笔成交`}
      subtitle="收盘价与我的成交。成本线是年初标记价基准，不是取得成本。"
    >
      <div className="min-h-0 flex-1 overflow-auto p-4">
        <div className="mb-2.5 text-[12px] text-muted">
          <Link href={backHref} className="text-cat1 no-underline">
            ← 持仓
          </Link>
        </div>
        <TickerView history={history} colorOf={accountRing(positions).colorOf} />
      </div>
    </ConsoleShell>
  );
}

import { fetchAccounts, fetchAnnualPerformance, fetchPositions } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { BucketsTable } from "./BucketsTable";
import { BucketDetail } from "./BucketDetail";
import { summariseBuckets } from "./summary";

/**
 * The buckets view.
 *
 * Shaped like the accounts view because it is the same holdings grouped
 * the other way: accounts answer "which broker holds this", buckets answer
 * "what is this money betting on". Neither can answer the other's question,
 * which is why KWEB spread across two Roth accounts needed this page.
 *
 * The totals are folded out of the positions response rather than fetched
 * from an aggregate endpoint, so a row and the total containing it cannot
 * disagree -- the property the day-change aggregates needed.
 */

export const dynamic = "force-dynamic";

export default async function BucketsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const raw = params.bucket;
  const wanted = Array.isArray(raw) ? raw[0] : raw;

  const [accounts, positions, annual] = await Promise.all([
    fetchAccounts(),
    fetchPositions(),
    fetchAnnualPerformance(),
  ]);
  const summary = summariseBuckets(
    positions,
    annual instanceof Error || annual === null ? null : annual.by_bucket,
  );

  // A slug matching no bucket leaves the panel closed. The URL is external
  // input and a stale bookmark must not become an error page.
  const selected = summary.buckets.some((b) => b.bucket === wanted) ? wanted! : null;

  return (
    <ConsoleShell
      active="buckets"
      positionCount={positions.length}
      accountCount={accounts.length}
      bucketCount={summary.buckets.length}
      stamp={quoteStamp(positions)}
      title="桶"
      count={`${summary.buckets.length} 个桶`}
      subtitle="桶与账户正交：同一个 ticker 无论在几个账户，桶只有一个。分桶经 MCP 完成。"
    >
      <div className="flex min-h-0 flex-1 overflow-hidden max-md:flex-col max-md:overflow-auto">
        <div className="min-w-0 flex-1 overflow-auto bg-surface max-md:flex-none">
          <BucketsTable summary={summary} positions={positions} />
        </div>
        {selected && (
          <div className="w-[380px] flex-none max-md:w-full">
            <BucketDetail bucket={selected} positions={positions} />
          </div>
        )}
      </div>
    </ConsoleShell>
  );
}

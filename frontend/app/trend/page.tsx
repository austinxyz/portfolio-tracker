import { fetchAccounts, fetchPositions, fetchTrend } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { BUCKET_LABELS } from "../buckets/summary";
import { readTrend } from "./query";
import { TrendView } from "./TrendView";

/**
 * The trend view: portfolio against benchmark, time-weighted.
 *
 * `force-dynamic`, and deliberately NO `revalidate`. A revalidate value
 * makes Next pre-render this route at build time, and the server-side
 * fetch below really does go out during the build -- so a deploy would
 * fail whenever the backend happened to be asleep, intermittently and with
 * no relation to the code being deployed.
 *
 * The three fetches run together rather than in sequence. On a cold Render
 * instance they queue behind one wake-up and finish together; serialising
 * them would add each round trip on top of it.
 */

export const dynamic = "force-dynamic";

export default async function TrendPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query = readTrend(params);

  const [trend, accounts, positions] = await Promise.all([
    fetchTrend(query.slice),
    fetchAccounts(),
    fetchPositions(),
  ]);

  // Only buckets something is actually held in. Offering all seven would
  // put five empty curves in the control, and an empty bucket is not a
  // thing the owner has.
  const held = new Set(
    positions.map((p) => p.bucket).filter((b): b is string => b !== null),
  );
  const buckets = Object.keys(BUCKET_LABELS)
    .filter((slug) => held.has(slug))
    .map((slug) => ({ slug, label: BUCKET_LABELS[slug] ?? slug }));

  return (
    <ConsoleShell
      active="trend"
      positionCount={positions.length}
      accountCount={accounts.length}
      stamp={quoteStamp(positions)}
      title="趋势"
      count={`${trend.points.length} 个交易日`}
      subtitle="时间加权收益率，与基准对照。加仓不会被算成上涨。"
    >
      <div className="min-h-0 flex-1 overflow-auto p-4">
        <TrendView
          trend={trend}
          query={query}
          accounts={accounts.map((a) => a.name)}
          buckets={buckets}
        />
      </div>
    </ConsoleShell>
  );
}

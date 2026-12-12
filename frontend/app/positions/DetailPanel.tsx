import { fetchTrades } from "@/lib/api";
import type { Position } from "@/lib/api";
import { PositionDetail } from "./PositionDetail";
import type { Filters } from "./query";

/**
 * The detail panel's own async boundary.
 *
 * Split out so the table does not wait on it. Everything the table needs
 * comes from the positions request; the trades are a second round trip, and
 * awaiting them in the page meant switching rows blanked the whole view for
 * the length of both.
 */
export async function DetailPanel({
  position,
  filters,
}: {
  position: Position;
  filters: Filters;
}) {
  const trades = await fetchTrades({
    ticker: position.ticker,
    account: position.account,
  });
  return <PositionDetail position={position} trades={trades} filters={filters} />;
}

/** The panel's shape while its trades are in flight.
 *
 * Sized like the real thing so the table beside it does not reflow when the
 * panel arrives — a layout shift at that moment reads as the page
 * re-rendering rather than as one part of it filling in. */
export function DetailPanelSkeleton() {
  return (
    <aside
      data-detail-skeleton
      className="w-[376px] flex-none border-l border-hair bg-surface max-md:w-full max-md:border-l-0"
    >
      <div className="border-b border-hair px-[18px] pb-3 pt-3.5">
        <div className="h-[22px] w-24 rounded bg-hair2" />
        <div className="mt-1.5 h-[18px] w-40 rounded bg-hair2" />
      </div>
      <div className="flex flex-col gap-3.5 px-[18px] py-3.5">
        <div className="h-[152px] rounded-lg border border-hair bg-surface2" />
        <div className="h-[104px] rounded-lg border border-hair bg-surface2" />
        <div className="h-[160px] rounded-lg border border-hair bg-surface2" />
      </div>
    </aside>
  );
}

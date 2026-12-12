import type { QuoteStamp } from "../ConsoleShell";
import { STALE_AFTER_DAYS } from "../tokens";

/**
 * The sidebar's one quote stamp.
 *
 * The backend reports how old a quote is and deliberately declines to judge
 * it, so the threshold lives here. Four days, not three: `price_age_days` is
 * plain calendar-day arithmetic, so a Friday close read on a normal Monday
 * is already 3 days old and 4 on the Tuesday after a Monday holiday — of
 * which the US market has about six a year. Nothing refreshes prices
 * automatically, so staleness is the ordinary state rather than a fault,
 * and an indicator that cries wolf six times a year stops being read.
 */
export function QuoteStampLine({
  stamp,
  compact = false,
}: {
  stamp: QuoteStamp;
  compact?: boolean;
}) {
  const { asOf, ageDays, olderCount } = stamp;
  const stale = ageDays !== null && ageDays > STALE_AFTER_DAYS;

  const dot = (
    <span
      className={"size-[5px] flex-none rounded-full " + (stale ? "bg-warn-bd" : "bg-brand")}
    />
  );
  const label = (
    <span>
      {asOf === null ? "无报价" : `报价 ${asOf}`}
      {stale && `（${ageDays} 天前）`}
      {olderCount > 0 && ` · ${olderCount} 个更旧`}
    </span>
  );

  if (compact) {
    return (
      <div
        {...(stale ? { "data-stale": "" } : {})}
        className={
          "flex flex-none items-center gap-1.5 font-mono text-[10.5px] " +
          (stale ? "text-warn-bd" : "text-nav-dim")
        }
      >
        {dot}
        {label}
      </div>
    );
  }

  return (
    <div className="border-t border-nav-line px-3.5 pb-3 pt-2.5">
      <div
        {...(stale ? { "data-stale": "" } : {})}
        className={
          "flex items-center gap-1.5 font-mono text-[10.5px] leading-relaxed " +
          (stale ? "text-warn-bd" : "text-nav-dim")
        }
      >
        {dot}
        {label}
      </div>
      <div className="pl-[11px] font-mono text-[10.5px] leading-relaxed text-nav-dim">
        生产库
      </div>
    </div>
  );
}

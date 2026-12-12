import { NO_VALUE } from "../format";
import { STALE_AFTER_DAYS } from "../tokens";

/**
 * Which two trading days the day's P&L compared.
 *
 * Required, not decoration. Nothing in this deployment refreshes prices, so
 * the newest row in the price table is routinely not today's — a Monday
 * morning normally shows Friday's close against Thursday's. The figure beside
 * this stamp looks identical in both cases, and this line is the only thing
 * that tells them apart.
 *
 * Staleness reuses STALE_AFTER_DAYS and the sidebar's plain calendar-day
 * subtraction rather than defining its own threshold. Two definitions of
 * "old" on one screen would be worse than no indicator at all.
 *
 * Being stale never blanks the figure: the existing requirement that stale
 * prices are used as-is and their timestamp exposed already refused a
 * freshness threshold, and this must not smuggle one back in.
 */
export function dayAgeDays(asOf: string, today: string): number {
  const a = Date.parse(`${asOf}T00:00:00Z`);
  const b = Date.parse(`${today}T00:00:00Z`);
  return Math.round((b - a) / 86_400_000);
}

export function DayStamp({
  dayAsOf,
  dayPrevAsOf,
  today,
}: {
  dayAsOf: string | null;
  dayPrevAsOf: string | null;
  today: string;
}) {
  const base = "font-mono text-[11.5px] leading-[1.4] ";

  if (dayAsOf === null || dayPrevAsOf === null) {
    return (
      <span data-testid="day-stamp" className={base + "text-muted"}>
        {NO_VALUE} 无可比的前一个交易日
      </span>
    );
  }

  const age = dayAgeDays(dayAsOf, today);
  const stale = age > STALE_AFTER_DAYS;

  return (
    <span
      data-testid="day-stamp"
      className={base + (stale ? "text-warn-fg" : "text-muted")}
    >
      {dayAsOf} 收盘 vs {dayPrevAsOf.slice(5)}
      {stale && ` · ${age} 天前`}
    </span>
  );
}

import type { Position } from "@/lib/api";
import { signed } from "../format";

/**
 * One line above the cards: which two trading days this page actually
 * compared, and which holding moved most today.
 *
 * Derived from the positions the page already fetched. The dates come from
 * `price_as_of` / `prev_price_as_of`, the same pair the grouped view stamps
 * its header with -- a second call to /api/portfolio/summary for the same
 * sentence would be a second source of truth for it.
 *
 * "Biggest" is by ABSOLUTE value. The question is which holding moved most
 * today, not which fell furthest; on a green day the most-fallen holding is
 * a small loss while the real story is a large gain.
 */

/** A position that actually has a comparison behind it. `day_change` and
 * `prev_price_as_of` are set together by the backend, so one narrowing
 * covers both. */
type Compared = Position & {
  day_change: number;
  price_as_of: string;
  prev_price_as_of: string;
};

function compared(positions: Position[]): Compared[] {
  return positions.filter(
    (p): p is Compared =>
      p.day_change !== null &&
      p.price_as_of !== null &&
      p.prev_price_as_of !== null,
  );
}

export function TopLine({ positions }: { positions: Position[] }) {
  const rows = compared(positions);

  const biggest = rows.reduce<Compared | null>(
    (a, b) => (a === null || Math.abs(b.day_change) > Math.abs(a.day_change) ? b : a),
    null,
  );

  return (
    <div
      data-testid="topline"
      className="mb-[14px] flex items-baseline justify-between gap-3 font-mono text-[11.5px] text-muted max-md:flex-col max-md:items-start max-md:gap-1"
    >
      <span>今日</span>
      {biggest === null ? (
        <span>无可比交易日 —— 价格表里只有一天</span>
      ) : (
        <span>
          {biggest.price_as_of} 收盘 vs {biggest.prev_price_as_of.slice(5)} ·{" "}
          {biggest.ticker} {signed(biggest.day_change)} 为最大变动
        </span>
      )}
    </div>
  );
}

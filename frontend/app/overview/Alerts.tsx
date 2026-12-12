import Link from "next/link";
import type { Position } from "@/lib/api";
import { GUARD_LABEL, guardOf, isAlerting, type Guard } from "../guard";
import { money, signed, NO_VALUE } from "../format";

/**
 * Positions that have crossed, or are approaching, a level their owner set.
 *
 * Renders nothing at all when there is nothing to report — an empty
 * "提醒" panel reads as a broken panel rather than as good news.
 *
 * Positions with no quote never appear here. `guardOf` returns "unquoted"
 * for them, which `isAlerting` excludes: an alert derived from a missing
 * price would be an assertion about a number nobody has.
 */

/** The two severities this panel distinguishes, worst first.
 *
 * Grouping comes BEFORE ordering, and that is the whole point of the
 * structure. The panel exists because a guard fired, not because something
 * moved: a holding sitting below its stop that barely budged today is the
 * row most worth seeing, and a flat sort by the day's move buries it under
 * every larger mover that is merely approaching a level.
 */
const SEVERITIES = [
  { key: "belowStop", title: "跌破 STOP", holds: (g: Guard) => g === "belowStop" },
  {
    key: "near",
    title: "接近 STOP / TARGET",
    holds: (g: Guard) => g === "nearStop" || g === "nearTarget",
  },
] as const;

/** Bigger moves first, in either direction; no day figure sorts last.
 *
 * Missing goes last rather than being dropped: the guard fired either way,
 * and sorting must not double as filtering. It is also not treated as 0,
 * which would place it among the genuinely flat holdings. */
function byMoveSize(a: Position, b: Position): number {
  const size = (p: Position) =>
    p.day_change === null ? -1 : Math.abs(p.day_change);
  return size(b) - size(a);
}

export function Alerts({ positions }: { positions: Position[] }) {
  const flagged = positions
    .map((p) => ({ p, g: guardOf(p) }))
    .filter(({ g }) => isAlerting(g));

  if (flagged.length === 0) return null;

  const groups = SEVERITIES.map((s) => ({
    title: s.title,
    rows: flagged
      .filter(({ g }) => s.holds(g))
      .sort((x, y) => byMoveSize(x.p, y.p)),
  })).filter((group) => group.rows.length > 0);

  return (
    <div className="overflow-hidden rounded-[10px] border border-hair bg-surface">
      <h3 className="m-0 border-b border-hair px-4 py-[11px] font-mono text-[11px] tracking-[.09em] text-muted">
        提醒
      </h3>
      {groups.map((group) => (
        <div key={group.title}>
          <div className="border-b border-hair2 bg-surface2 px-4 pb-[5px] pt-[7px] font-mono text-[10.5px] font-medium tracking-[.08em] text-muted2">
            {group.title}
          </div>
          {group.rows.map(({ p, g }) => (
        <Link
          key={`${p.ticker}-${p.account}`}
          data-alert-ticker={p.ticker}
          href={`/positions?ticker=${encodeURIComponent(p.ticker)}&account=${encodeURIComponent(p.account)}`}
          className="flex items-start gap-2.5 border-b border-hair2 px-4 py-3 last:border-b-0"
        >
          <span
            className={
              "mt-1.5 size-1.5 flex-none rounded-full " +
              (g === "nearTarget" ? "bg-gain" : "bg-loss")
            }
          />
          <span>
            <span className="block text-[13px] font-medium">
              {p.ticker} · {GUARD_LABEL[g]}
            </span>
            <span className="block text-[11.5px] text-muted">
              {g === "belowStop"
                ? `现价 ${money(p.price!)}，低于 stop ${money(p.stop!)}。未实现 ${
                    p.unrealized_pnl === null ? "—" : signed(p.unrealized_pnl)
                  }。`
                : g === "nearTarget"
                  ? `现价 ${money(p.price!)} 已接近 target ${money(p.target1!)}。`
                  : `现价 ${money(p.price!)} 已接近 stop ${money(p.stop!)}。`}
            </span>
          </span>
          <span className="flex-1" />
          <span
            className={
              "flex-none font-mono text-[12.5px] tabular-nums " +
              (p.day_change === null
                ? "text-muted2"
                : p.day_change >= 0
                  ? "text-gain"
                  : "text-loss")
            }
          >
            {p.day_change === null ? NO_VALUE : signed(p.day_change)}
          </span>
        </Link>
          ))}
        </div>
      ))}
    </div>
  );
}

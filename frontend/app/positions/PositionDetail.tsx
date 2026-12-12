import Link from "next/link";
import type { Position, Trade } from "@/lib/api";
import { GUARD_LABEL, guardOf } from "../guard";
import { money, pct, signed } from "../format";
import { closeHref, tickerHref, type Filters } from "./query";

/**
 * The panel beside the table.
 *
 * Three differences from the design source, all deliberate. There is no
 * realised stat and no tab bar: the backend has no realised figure, and a
 * tab strip with one surviving tab explains nothing. There is no company
 * name because no endpoint carries one.
 *
 * The date row says 基线日, not the design's 建仓于. data-import defines
 * opening_date as a day-0 baseline rather than a first purchase, and most
 * lots have none — calling 2026-01-01 an entry date would be wrong in the
 * way that looks entirely reasonable.
 */

function Stat({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: string;
  hint: string;
  tone?: "gain" | "loss";
}) {
  return (
    <div data-stat className="bg-surface px-[13px] py-[11px]">
      <div className="mb-1 font-mono text-[10px] tracking-[.09em] text-muted">{label}</div>
      <div
        className={
          "font-mono text-[15px] font-semibold tabular-nums " +
          (tone === "gain" ? "text-gain" : tone === "loss" ? "text-loss" : "")
        }
      >
        {value}
      </div>
      <div className="mt-0.5 font-mono text-[10.5px] text-muted2">{hint}</div>
    </div>
  );
}

/** Where stop / cost / price / target sit relative to one another.
 *
 * Drawn only when there is a price: without one there is no "you are here",
 * and an axis showing only the owner's own levels would invite reading a
 * position into it that nobody measured. */
function PriceAxis({ p }: { p: Position }) {
  if (p.price === null) return null;
  const cost = p.avg_cost ?? p.price;
  const lo = Math.min(p.stop ?? cost, cost, p.price) * 0.94;
  const hi = Math.max(p.target1 ?? cost, cost, p.price) * 1.06;
  const at = (v: number) => `${(((v - lo) / (hi - lo)) * 100).toFixed(1)}%`;
  const g = guardOf(p);

  return (
    <div className="rounded-lg border border-hair p-[13px]">
      <div className="mb-3 flex items-center justify-between">
        <span className="font-mono text-[10.5px] tracking-[.09em] text-muted">
          STOP / TARGET
        </span>
        <span className="inline-flex rounded-lg bg-page px-2 py-0.5 text-[11.5px] font-medium text-[#475569]">
          {GUARD_LABEL[g]}
        </span>
      </div>
      <div className="relative h-[26px]">
        <div className="absolute inset-x-0 top-3 h-0.5 bg-hair" />
        {p.stop !== null && (
          <div
            data-axis="stop"
            className="absolute top-1.5 -ml-1.5 size-3 rounded-full border-2 border-white bg-loss"
            style={{ left: at(p.stop) }}
          />
        )}
        <div
          data-axis="cost"
          className="absolute top-2 -ml-1 size-2 rounded-full border-2 border-white bg-muted2"
          style={{ left: at(cost) }}
        />
        <div
          data-axis="price"
          className="absolute top-0.5 -ml-px h-[22px] w-0.5 bg-ink"
          style={{ left: at(p.price) }}
        />
        {p.target1 !== null && (
          <div
            data-axis="target"
            className="absolute top-1.5 -ml-1.5 size-3 rounded-full border-2 border-white bg-gain"
            style={{ left: at(p.target1) }}
          />
        )}
      </div>
      <div className="mt-0.5 flex justify-between font-mono text-[11px] text-muted">
        <span>stop {p.stop === null ? "未设" : money(p.stop)}</span>
        <span>成本 {money(cost)}</span>
        <span>target {p.target1 === null ? "未设" : money(p.target1)}</span>
      </div>
    </div>
  );
}

export function PositionDetail({
  position: p,
  trades,
  filters = {},
}: {
  position: Position;
  trades: Trade[];
  filters?: Filters;
}) {
  const gain = (p.unrealized_pnl ?? 0) >= 0;
  const rows = [...trades].sort((a, b) =>
    a.trade_date === b.trade_date
      ? b.created_at.localeCompare(a.created_at)
      : b.trade_date.localeCompare(a.trade_date),
  );

  return (
    <aside className="w-[376px] flex-none overflow-y-auto border-l border-hair bg-surface max-md:w-full max-md:border-l-0">
      <div className="flex items-start justify-between gap-2.5 border-b border-hair px-[18px] pb-3 pt-3.5">
        <div>
          <div className="font-mono text-[18px] font-semibold">{p.ticker}</div>
          <div className="mt-1.5 flex items-center gap-1.5">
            <span className="inline-flex rounded-lg bg-page px-2 py-0.5 text-[11.5px] font-medium text-[#475569]">
              {p.account}
            </span>
            {p.opening_date !== null && (
              <span className="font-mono text-[11.5px] text-muted2">
                基线日 {p.opening_date}
              </span>
            )}
          </div>
          {/* Out to the ticker's own page. NO chart here: 340px of panel
              against 155 trading days is 2.2px a day, and a fill marker is
              8px wide -- the dollar-cost-averaged names would render as a
              picket fence. Nor a small chart plus a link to a big one:
              two surfaces drawing one encoding is what shipped an account
              in two different colours. */}
          <Link
            href={tickerHref(filters, p.ticker)}
            data-ticker-link
            className="mt-2 inline-block font-mono text-[11.5px] text-cat1 no-underline"
          >
            走势与成交 →
          </Link>
        </div>
        <Link
          href={closeHref(filters)}
          aria-label="关闭"
          className="size-[26px] flex-none rounded-lg border border-hair bg-page text-center text-sm leading-[24px] text-muted"
        >
          ×
        </Link>
      </div>

      <div className="flex flex-col gap-3.5 px-[18px] py-3.5">
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-hair bg-hair">
          <Stat
            label="市值"
            value={p.market_value === null ? "—" : money(p.market_value)}
            hint={`${p.current_shares} 股${p.price === null ? "" : ` @ ${money(p.price)}`}`}
          />
          <Stat
            label="成本"
            value={money(p.cost_basis)}
            hint={p.avg_cost === null ? "" : `均价 ${money(p.avg_cost)}`}
          />
          <Stat
            label="未实现"
            value={p.unrealized_pnl === null ? "—" : signed(p.unrealized_pnl)}
            hint={p.unrealized_pnl_pct === null ? "" : pct(p.unrealized_pnl_pct)}
            tone={p.unrealized_pnl === null ? undefined : gain ? "gain" : "loss"}
          />
          <div className="bg-surface2" />
        </div>

        <PriceAxis p={p} />

        <div data-trades>
          <div className="mb-2.5 font-mono text-[10.5px] tracking-[.09em] text-muted">
            交易记录 · {rows.length}
          </div>
          <div className="overflow-hidden rounded-lg border border-hair">
            {rows.length === 0 ? (
              <div className="px-[13px] py-4 text-center text-[12.5px] text-muted">
                没有交易记录
              </div>
            ) : (
              rows.map((t) => (
                <div
                  key={t.id}
                  className="flex items-center justify-between gap-2.5 border-b border-hair2 px-[13px] py-2.5 last:border-b-0"
                >
                  <div className="flex items-center gap-2.5">
                    <span
                      className={
                        "inline-flex rounded-md px-[7px] py-0.5 font-mono text-[10.5px] font-medium " +
                        (t.action === "sell"
                          ? "bg-[#fee2e2] text-[#991b1b]"
                          : "bg-[#dcfce7] text-[#166534]")
                      }
                    >
                      {t.action.toUpperCase()}
                    </span>
                    <div>
                      <div className="font-mono text-[12.5px]">
                        {t.shares} @ {money(t.price)}
                      </div>
                      <div data-trade-date className="font-mono text-[10.5px] text-muted2">
                        {t.trade_date}
                      </div>
                    </div>
                  </div>
                  <div className="text-right font-mono text-[12.5px] font-medium tabular-nums">
                    {money(t.net_amount)}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </aside>
  );
}

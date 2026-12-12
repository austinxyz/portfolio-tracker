import Link from "next/link";
import type { Account, Position } from "@/lib/api";
import { money, pct, signed, NO_VALUE } from "../format";
import { accountMoney } from "./money";
import { TaxPill } from "./AccountsTable";
import { TAX_NOTE } from "./tax";
import { REST_KEY, ringSegments } from "../palette";
import { Ring } from "../Ring";

/**
 * The panel beside the accounts table.
 *
 * Three stats, all money. The position count sits in the title row instead
 * of becoming a fourth tile: a count in a grid of dollar figures reads as
 * another dollar figure. There is no 已实现 stat — see AccountsTable.
 *
 * Every figure comes from accountMoney, so an account that holds something
 * it could not price shows em dashes here for the same reason it does in
 * the table, rather than a zero the panel would be inventing.
 */

function Stat({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "gain" | "loss";
}) {
  return (
    <div data-stat className="bg-surface px-[13px] py-[11px]">
      <div
        data-stat-label
        className="mb-1 font-mono text-[10px] tracking-[.09em] text-muted"
      >
        {label}
      </div>
      <div
        data-stat-value
        className={
          "font-mono text-[15px] font-semibold tabular-nums " +
          (tone === "gain" ? "text-gain" : tone === "loss" ? "text-loss" : "")
        }
      >
        {value}
      </div>
    </div>
  );
}

export function AccountDetail({
  account,
  positions,
}: {
  account: Account;
  positions: Position[];
}) {
  const mine = positions.filter((p) => p.account === account.name);
  const m = accountMoney(mine);
  const amount = (n: number | null) => (n === null ? NO_VALUE : money(n));

  // This account's own holdings, split by ticker. The denominator is this
  // account's priced value -- the THIRD one a reader meets on this screen,
  // after the table's share column and the ring below it.
  //
  // An account can easily hold more than seven tickers, so the fold is not
  // a corner here. Rows past the sixth keep their row and share one neutral
  // arc; `colorOf` answers for them, which is what gives them a grey dot
  // rather than none.
  const priced = mine.filter((p) => p.market_value !== null);
  const ownValue = m.value ?? 0;
  const ring = ringSegments(
    priced.map((p) => ({ key: p.ticker, value: p.market_value as number })),
  );
  const drawn = new Set(priced.map((p) => p.ticker));
  const rest = ring.segments.find((s) => s.key === REST_KEY);

  return (
    <aside className="flex h-full flex-col overflow-y-auto border-l border-hair bg-surface2">
      <div
        data-detail-head
        className="border-b border-hair bg-surface px-[18px] py-[15px]"
      >
        <div className="text-[15px] font-semibold">{account.name}</div>
        <div className="mt-1.5 flex items-center gap-2 text-[12px] text-muted">
          <TaxPill taxType={account.tax_type} />
          {/* The count belongs to the account, not to the money. */}
          <span>· {account.position_count} 个持仓</span>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-px border-b border-hair bg-hair">
        <Stat label="市值" value={amount(m.value)} />
        <Stat label="成本" value={amount(m.basis)} />
        <Stat
          label="未实现"
          value={
            m.unrealized === null
              ? NO_VALUE
              : m.unrealized === 0
                ? money(0)
                : signed(m.unrealized)
          }
          tone={
            m.unrealized === null || m.unrealized === 0
              ? undefined
              : m.unrealized > 0
                ? "gain"
                : "loss"
          }
        />
      </div>

      {/* Two sentences, because the gap means two different things.
          With some quotes the stats above are real and low; with none
          they are em dashes, and calling those an understatement would
          describe a number the panel is not showing. */}
      {m.missing > 0 && (
        <div
          data-missing-note
          className="border-b border-hair bg-warn-bg px-[18px] py-2 text-[11.5px] text-warn-fg"
        >
          {m.value === null
            ? `${m.missing} 个缺报价，这个账户的持仓全部没有报价，金额加不出来`
            : `${m.missing} 个缺报价，上面的金额是低估`}
        </div>
      )}

      <div className="px-[18px] py-[15px]">
        <div className="mb-2.5 font-mono text-[10.5px] tracking-[.09em] text-muted">
          持仓 · {mine.length}
        </div>

        {ownValue > 0 && (
          <div
            data-ring="holdings"
            className="mb-4 flex flex-col items-center gap-3"
          >
            <Ring
              segments={ring.segments.map((s) => ({
                key: s.key,
                label: s.key === REST_KEY ? `其他 ${s.count} 个` : s.key,
                share: (s.value / ownValue) * 100,
                color: s.color,
              }))}
              size={196}
              centerLabel="账户市值"
              centerValue={money(ownValue)}
            />
            {/* No JSX line break inside a sentence: a newline between two
                Chinese clauses renders as a stray space. */}
            <div data-ring-denominator className="w-full text-[11.5px] text-muted">
              {rest && (
                <>环上末段是<b className="font-semibold text-ink">其他 {rest.count} 个</b>（{money(rest.value)}），下面仍逐行列出。</>
              )}
              占比的分母是<b className="font-semibold text-ink">这个账户的已定价市值</b>（{money(ownValue)}），与表格那一列的分母不同。
            </div>
          </div>
        )}

        {mine.length === 0 ? (
          <div className="rounded-lg border border-dashed border-hair px-4 py-6 text-center">
            <div className="text-[13px] font-medium text-[#334155]">这个账户还没有持仓</div>
            <div className="mt-1.5 text-[12px] text-muted">
              经 Claude skill 用 record_trade 记下第一笔交易后，这里会出现。
            </div>
          </div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-hair">
            {mine.map((p) => (
              <Link
                key={p.ticker}
                data-holding={p.ticker}
                href={`/positions?ticker=${encodeURIComponent(p.ticker)}&account=${encodeURIComponent(p.account)}`}
                className="flex items-center justify-between border-b border-hair2 bg-surface px-3 py-2.5 last:border-b-0"
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  {/* A folded holding gets the remainder's neutral dot, not
                      nothing: it HAS an arc, it shares one. No dot is what a
                      holding with no arc at all looks like, and the two must
                      not be confusable. */}
                  {drawn.has(p.ticker) ? (
                    <span
                      data-dot
                      className="size-[9px] flex-none rounded-[3px]"
                      style={{ background: ring.colorOf(p.ticker) }}
                    />
                  ) : (
                    <span className="size-[9px] flex-none" />
                  )}
                  <span className="font-mono text-[12.5px] font-semibold">{p.ticker}</span>
                </span>
                <span className="flex items-center gap-2.5">
                  <span className="font-mono text-[12px] tabular-nums">
                    {p.market_value === null ? NO_VALUE : money(p.market_value)}
                  </span>
                  <span
                    className={
                      "w-[62px] text-right font-mono text-[11.5px] " +
                      (p.unrealized_pnl_pct === null
                        ? "text-muted2"
                        : p.unrealized_pnl_pct >= 0
                          ? "text-gain"
                          : "text-loss")
                    }
                  >
                    {p.unrealized_pnl_pct === null ? NO_VALUE : pct(p.unrealized_pnl_pct)}
                  </span>
                </span>
              </Link>
            ))}
          </div>
        )}
      </div>

      <div
        data-tax-note
        className="mt-auto border-t border-hair px-[18px] py-3 text-[11.5px] leading-relaxed text-muted"
      >
        {TAX_NOTE}
      </div>
    </aside>
  );
}

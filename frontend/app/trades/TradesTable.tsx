import Link from "next/link";

import type { Trade } from "@/lib/api";
import { money, signed, NO_VALUE } from "../format";
import { selectHref } from "../positions/query";

/**
 * The trade ledger.
 *
 * Rows are rendered in the order they arrive. The backend orders by
 * `trade_date desc, created_at desc`; sorting again here would agree with
 * that today and drift from it the first time either side changes, and
 * the console has no ordering knowledge the query lacks.
 *
 * Amounts are magnitudes on both sides — `action` is what says which way
 * the money went — so the column carries no sign. A signed column would
 * invite summing it into a net cash figure, which `trades` cannot support:
 * it does not record the cost basis of a sale.
 *
 * Rows link to the position, not to the trade. A trade has no page of its
 * own, and the ledger's usual next question is "what do I hold now?".
 */

/** 成交额, not 金额. The positions page shows 市值 -- what a holding is
 *  worth now -- and a column called 金额 in a ledger reads as the same
 *  kind of number. It is not: it is shares x the price of that trade, and
 *  it does not move when the quote does. */
const HEADS = ["日期", "方向", "代码", "账户", "股数", "价格", "成交额", "已实现"];

/** What the amount meant, in the direction the trade went. The magnitude
 *  is identical either way -- `action` is the only thing that says which
 *  -- so the cell carries its own explanation rather than relying on the
 *  reader to pair it with a pill two columns away. */
const AMOUNT_TITLE: Record<string, string> = {
  buy: "买入付出，含手续费。按成交价计，不随现价变动。",
  sell: "卖出收到，已扣手续费。按成交价计，不随现价变动。",
};

/** BUY and SELL, in the design source's two palettes. Written as literal
 *  classes rather than composed, because Tailwind only emits classes it
 *  can see whole in the source. */
const ACTION_PILL: Record<string, string> = {
  buy: "bg-[#dcfce7] text-[#166534]",
  sell: "bg-[#fee2e2] text-[#991b1b]",
};

function ActionPill({ action }: { action: string }) {
  return (
    <span
      data-action-pill
      className={
        "inline-flex rounded-lg px-2 py-0.5 font-mono text-[11px] font-semibold tracking-[.04em] " +
        // An action this build does not know still has to be readable.
        (ACTION_PILL[action] ?? "bg-page text-[#475569]")
      }
    >
      {action.toUpperCase()}
    </span>
  );
}

export function TradesTable({
  trades,
  filtered = false,
}: {
  trades: Trade[];
  /** Whether the empty result is the ledger's or the filter's doing. */
  filtered?: boolean;
}) {
  if (trades.length === 0) {
    // Two different facts, two different sentences. "还没有交易记录" for a
    // filter that matched nothing reads as data loss.
    return (
      <div className="px-6 py-16 text-center">
        <div className="text-sm font-medium text-[#334155]">
          {filtered ? "没有符合条件的交易" : "还没有交易记录"}
        </div>
        {/* No "N 笔交易中没有匹配的": the filtering happened on the
            server, so the only count in hand is the filtered one. Naming
            the ledger's size would take the second query the proposal
            declined. */}
        <div className="mt-1.5 text-[12.5px] text-muted">
          {filtered
            ? "换个方向、账户或日期区间再看。"
            : "经 Claude skill 用 record_trade 记下第一笔交易后，这里会出现。"}
        </div>
      </div>
    );
  }

  return (
    <table
      className="w-full table-fixed border-separate border-spacing-0"
      style={{ minWidth: 860 }}
    >
      <colgroup>
        <col className="w-[13%]" />
        <col className="w-[10%]" />
        <col className="w-[12%]" />
        <col className="w-[18%]" />
        <col className="w-[9%]" />
        <col className="w-[11%]" />
        <col className="w-[13%]" />
        <col className="w-[14%]" />
      </colgroup>
      <thead>
        <tr>
          {HEADS.map((h, i) => (
            <th
              key={h}
              className={
                "sticky top-0 z-[2] h-[34px] border-b border-hair bg-surface2 px-3.5 " +
                "font-mono text-[11px] font-medium tracking-[.09em] text-muted " +
                (i >= 4 ? "text-right" : "text-left")
              }
            >
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {trades.map((t) => {
          const cell = "h-[46px] border-b border-hair2 px-3.5";
          const num = cell + " text-right font-mono text-[12.5px] tabular-nums";
          return (
            <tr key={t.id} data-trade-row={t.id}>
              <td className={cell + " font-mono text-[12.5px] text-muted"}>
                {/* Links from the date cell so the whole row has one
                    obvious target, and so the ticker cell can stay plain
                    text for the order assertions. */}
                <Link href={selectHref({}, t.ticker, t.account)} data-trade-link>
                  {t.trade_date}
                </Link>
              </td>
              <td className={cell}>
                <ActionPill action={t.action} />
              </td>
              <td className={cell}>
                <span data-col="ticker" className="font-mono text-[13px] font-semibold">
                  {t.ticker}
                </span>
              </td>
              <td className={cell}>
                <span className="inline-flex max-w-full truncate rounded-lg bg-page px-2 py-0.5 text-[11.5px] font-medium text-[#475569]">
                  {t.account}
                </span>
              </td>
              <td className={num}>{t.shares}</td>
              <td className={num}>{money(t.price)}</td>
              <td className={num} data-col="amount" title={AMOUNT_TITLE[t.action]}>
                {money(t.net_amount)}
              </td>
              {/* Three states, not two. A sale that broke even shows
                  $0.00 -- it is a real zero. A buy, or a sale recorded
                  before the backend captured the cost, shows an em dash:
                  no cost record is not the same fact as no gain. No
                  percentage: every cell in this table is one line at 46px
                  and a second one would push the whole table open. */}
              <td
                className={
                  num +
                  (t.realized_pnl === null || t.realized_pnl === 0
                    ? ""
                    : t.realized_pnl > 0
                      ? " text-gain"
                      : " text-loss")
                }
                data-col="realized"
              >
                {t.realized_pnl === null
                  ? NO_VALUE
                  : t.realized_pnl === 0
                    ? money(0)
                    : signed(t.realized_pnl)}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

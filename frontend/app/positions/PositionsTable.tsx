import Link from "next/link";
import type { OrderState, Position } from "@/lib/api";
import { GUARD_LABEL, guardOf, type Guard } from "../guard";
import { money, pct, signed, NO_VALUE } from "../format";
import { selectHref, type Filters } from "./query";
import { BUCKET_LABELS } from "../buckets/summary";

/**
 * The positions table.
 *
 * `narrow` drops 成本价 and 现价 when the detail panel is open, matching the
 * design source. The table keeps a min-width in that state so the money
 * columns scroll inside their own container rather than being squeezed —
 * at 1080px with the panel open there are only 488px left, and a ten-glyph
 * amount like "$48,250.00" does not fit in the 39px the columns would
 * otherwise get.
 */

const PILL: Record<Guard, string> = {
  unquoted: "bg-warn-bg text-warn-fg",
  belowStop: "bg-loss text-white",
  nearStop: "bg-[#fee2e2] text-[#991b1b]",
  nearTarget: "bg-[#dcfce7] text-[#166534]",
  inBand: "bg-page text-[#475569]",
  unset: "bg-page text-muted2",
};

/** True only for a state the backend actually sent.
 *
 * NOT `!== null`. The two services deploy separately, so on every release
 * the front end runs against the previous backend for a while and these
 * keys are simply absent -- and `undefined !== null` is true, which is how
 * a page here once rendered "比 undefined". `tsc` says nothing: the type
 * claims the key is there. */
function stated(value: OrderState | null | undefined): value is OrderState {
  return value === "live" || value === "planned" || value === "unknown";
}

/** Three channels, because one is not enough.
 *
 * Measured on the mock against this palette: `live` 20.01 contrast on
 * white, `planned` 4.76, `unknown` 2.56. `live` and `planned` sit 4.20
 * apart and differ in weight too, but PLANNED AND UNKNOWN ARE 1.86 APART
 * -- and the dot telling them apart is 9px. Two weak channels stacked are
 * still a weak channel, so `unknown` also gets brackets: a shape that
 * survives any font size and does not depend on colour at all. */
const TIER: Record<OrderState, string> = {
  live: "font-semibold text-ink",
  planned: "text-muted",
  unknown: "text-muted2",
};

/** The state is written in WORDS, not encoded in a mark.
 *
 * The first version used a filled vs hollow dot over three greys.
 * Measured: live 20.01 contrast on white, planned 4.76, unknown 2.56, so
 * live and planned sat 4.20 apart with a weight difference as well.
 * Those numbers say the three RENDER differently. They do not say a
 * reader scanning the column can tell which is which, and on the real
 * page the owner could not -- the glyph carrying it was 9px.
 *
 * A word needs no legend, survives any font size, and does not lean on
 * colour. The greys stay as a second channel rather than the only one.
 * `unknown` keeps its brackets and takes no word: the whole point of it
 * is that nobody said anything there is to write down. */
const WORD: Record<OrderState, string> = {
  live: "\u6302",
  planned: "\u8ba1",
  unknown: "",
};

function Level({
  name,
  value,
  state,
}: {
  name: string;
  value: number | null;
  state: OrderState | null | undefined;
}) {
  const known = stated(state);
  const body =
    value === null
      ? NO_VALUE
      : !known
        ? `${value}`
        : state === "unknown"
          ? `(${value})`
          : `${WORD[state]} ${value}`;
  return (
    <span
      data-level={name}
      data-order={known ? state : undefined}
      className={known ? TIER[state] : "text-muted2"}
    >
      {body}
    </span>
  );
}

function Levels({ p }: { p: Position }) {
  return (
    // nowrap, measured rather than assumed. At 390 this column is 45px
    // wide, and three numbers plus two separators wrapped to FIVE lines
    // (87px) -- the two-number version never did. The table already
    // scrolls horizontally at that width, so keeping the group on one
    // line costs nothing that was not already being paid, while letting
    // it wrap costs every row's height.
    <span className="ml-2 whitespace-nowrap font-mono text-[11.5px] text-muted2">
      <Level name="stop" value={p.stop} state={p.stop_order} />
      {" / "}
      <Level name="target1" value={p.target1} state={p.target1_order} />
      {" / "}
      <Level name="target2" value={p.target2} state={p.target2_order} />
    </span>
  );
}

/** A stop marked as resting at the broker, with the price already through
 *  it and the position still held.
 *
 *  If the order were really there the owner would be out, so this is one
 *  of three things: the order was cancelled, it filled and nobody recorded
 *  it, or the quote is stale. Which is why the SENTENCE CARRIES THE QUOTE
 *  DATE -- without it, "the price is a week old" reads as "the order
 *  broke", a claim false on half its range and perfectly ordinary on the
 *  other half.
 *
 *  Not a guard state. `guardOf` answers "where is the price relative to
 *  the levels"; this answers "two sources disagree", which is a different
 *  question and is why the six states are left alone. */
function breachedLiveStops(positions: Position[]): Position[] {
  return positions.filter(
    (p) =>
      stated(p.stop_order) &&
      p.stop_order === "live" &&
      p.price !== null &&
      p.stop !== null &&
      p.price <= p.stop,
  );
}

/**
 * What the rows on screen add up to.
 *
 * It follows the filter rather than the portfolio, because it sits at the
 * bottom of the table and the only honest reading of a number there is
 * "the sum of what is above it".
 *
 * Share counts are not summed. Forty shares of one thing plus forty of
 * another is not eighty of anything, and a number in that column would
 * invite the reading.
 *
 * Unquoted rows are excluded and counted, the same rule the backend applies
 * to its own totals: a missing quote makes the sum an understatement, not
 * a position worth zero.
 */
function TotalsRow({
  positions,
  narrow,
}: {
  positions: Position[];
  narrow: boolean;
}) {
  const priced = positions.filter((p) => p.market_value !== null);
  const missing = positions.length - priced.length;
  const value = priced.reduce((s, p) => s + (p.market_value ?? 0), 0);
  const pnl = priced.reduce((s, p) => s + (p.unrealized_pnl ?? 0), 0);
  const basis = priced.reduce((s, p) => s + p.cost_basis, 0);

  // `is not null`, not a truthiness test. A position that happened not to
  // move contributes 0 and IS part of the day; a position with no
  // comparable prior day contributes nothing and must not be counted as
  // flat. `p.day_change || 0` collapses the two.
  const comparable = positions.filter((p) => p.day_change !== null);
  const dayTotal = comparable.reduce((s, p) => s + p.day_change!, 0);

  const label =
    "sticky bottom-0 z-[2] h-[46px] border-t border-hair bg-surface2 px-3.5 " +
    "font-medium";
  const num = label + " text-right font-mono text-[12.5px] tabular-nums";

  return (
    <tfoot>
      <tr>
        <td className={label + " text-[12.5px]"} colSpan={2}>
          总计 {positions.length} 行
          {missing > 0 && (
            <span className="ml-2 font-normal text-warn-fg">
              （{missing} 个缺报价未计入）
            </span>
          )}
        </td>
        {/* Deliberately blank: shares of different things do not add. */}
        <td className={num} />
        {/* 成本价 and 现价: per-share figures, which do not add either. */}
        {!narrow && <td className={num} />}
        {!narrow && <td className={num} />}
        <td
          data-col="day"
          className={
            num +
            (comparable.length === 0
              ? ""
              : dayTotal >= 0
                ? " text-gain"
                : " text-loss")
          }
        >
          {comparable.length === 0 ? NO_VALUE : signed(dayTotal)}
          {comparable.length > 0 && comparable.length < positions.length && (
            <div className="text-[11px] font-normal text-muted">
              {positions.length - comparable.length} 无对比日
            </div>
          )}
        </td>
        <td className={num}>{money(value)}</td>
        <td className={num + (pnl >= 0 ? " text-gain" : " text-loss")}>
          {signed(pnl)}
          {basis !== 0 && (
            <div className="text-[11px] font-normal">{pct((pnl / basis) * 100)}</div>
          )}
        </td>
        <td className={label} />
      </tr>
    </tfoot>
  );
}

export function PositionsTable({
  positions,
  narrow = false,
  selected,
  filtered = false,
  totalCount = 0,
  filters = {},
}: {
  positions: Position[];
  narrow?: boolean;
  selected?: { ticker: string; account: string };
  filtered?: boolean;
  totalCount?: number;
  filters?: Filters;
}) {
  if (positions.length === 0) {
    // Two different facts, so two different sentences. Saying "没有持仓"
    // for a filter that matched nothing reads as data loss.
    return (
      <div className="px-6 py-16 text-center">
        <div className="text-sm font-medium text-[#334155]">
          {filtered ? "没有符合条件的持仓" : "还没有持仓"}
        </div>
        <div className="mt-1.5 text-[12.5px] text-muted">
          {filtered
            ? `${totalCount} 个持仓中没有匹配当前筛选的。`
            : "经 Claude skill 用 record_trade 记下第一笔交易后，这里会出现。"}
        </div>
      </div>
    );
  }

  // 当日 stays in both layouts. It is the only column whose value is about
  // today, so dropping it with the panel open would make the narrow table
  // answer a different question rather than a smaller one.
  const heads = narrow
    ? ["代码", "账户", "股数", "当日", "市值", "未实现盈亏", "stop / T1 / T2"]
    : [
        "代码",
        "账户",
        "桶",
        "股数",
        "成本价",
        "现价",
        "当日",
        "市值",
        "未实现盈亏",
        "stop / T1 / T2",
      ];

  // By NAME, not by position. The old predicate was `i >= 2 && i < last`,
  // written when index 2 was always 股数; inserting 桶 there right-aligned
  // a text column's header over left-aligned cells. Alignment is a property
  // of what the column holds, so the column says which it is.
  const RIGHT = new Set(["股数", "成本价", "现价", "当日", "市值", "未实现盈亏"]);

  return (
    <table
      className="w-full table-fixed border-separate border-spacing-0"
      // One place, both layouts. Split across a class and an inline style
      // the inline one silently wins, so a later `md:min-w-[...]` would
      // look applied and do nothing. Below either floor the columns
      // compress until the money no longer fits, and a number you cannot
      // read is worse than one you have to scroll to.
      style={{ minWidth: narrow ? 600 : 760 }}
    >
      <thead>
        <tr>
          {heads.map((h) => (
            <th
              key={h}
              className={
                "sticky top-0 z-[2] h-[34px] border-b border-hair bg-surface2 px-3.5 " +
                "font-mono text-[11px] font-medium tracking-[.09em] text-muted " +
                (RIGHT.has(h) ? "text-right" : "text-left")
              }
            >
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {positions.map((p) => {
          const g = guardOf(p);
          const on =
            selected?.ticker === p.ticker && selected?.account === p.account;
          const cell =
            "h-[46px] border-b border-hair2 px-3.5 " + (on ? "bg-sel" : "");
          const num = cell + " text-right font-mono text-[12.5px] tabular-nums";
          const gain = (p.unrealized_pnl ?? 0) >= 0;
          return (
            <tr key={`${p.ticker}-${p.account}`} className={on ? "bg-sel" : ""}>
              <td className={cell}>
                <Link
                  href={selectHref(filters, p.ticker, p.account)}
                  className="flex items-center gap-2"
                >
                  <span
                    className={
                      "size-1.5 flex-none rounded-full " +
                      (p.market_value === null
                        ? "bg-[#cbd5e1]"
                        : gain
                          ? "bg-gain"
                          : "bg-loss")
                    }
                  />
                  <span className="font-mono text-[13px] font-semibold">{p.ticker}</span>
                </Link>
              </td>
              <td className={cell}>
                <span className="inline-flex rounded-lg bg-page px-2 py-0.5 text-[11.5px] font-medium text-[#475569]">
                  {p.account}
                </span>
              </td>
              {/* Out with 成本价 and 现价 when the panel is open: the narrow
                  table's bargain is fewer columns, not a different set of
                  questions. */}
              {!narrow && (
                <td className={cell} data-col="bucket">
                  {p.bucket === null ? (
                    <span className="text-muted2">{NO_VALUE}</span>
                  ) : (
                    <span className="text-[12.5px]">
                      {BUCKET_LABELS[p.bucket] ?? p.bucket}
                    </span>
                  )}
                </td>
              )}
              <td className={num}>{p.current_shares}</td>
              {!narrow && (
                <td className={num}>{p.avg_cost === null ? NO_VALUE : money(p.avg_cost)}</td>
              )}
              {!narrow && (
                <td className={num} data-col="price">
                  {p.price === null ? NO_VALUE : money(p.price)}
                  {/* Dropped entirely without a comparable day. A dash or a
                      zero here would both read as a prior close, and "there
                      was no prior close" is a different claim. */}
                  {p.prev_price !== null && (
                    <div className="text-[11px] font-normal text-muted">
                      昨收 {money(p.prev_price)}
                    </div>
                  )}
                </td>
              )}
              <td
                data-col="day"
                className={
                  num +
                  (p.day_change === null
                    ? ""
                    : p.day_change >= 0
                      ? " text-gain"
                      : " text-loss")
                }
              >
                {p.day_change === null ? (
                  NO_VALUE
                ) : (
                  <>
                    {signed(p.day_change)}
                    {p.day_change_pct !== null && (
                      <div className="text-[11px]">{pct(p.day_change_pct)}</div>
                    )}
                  </>
                )}
              </td>
              <td className={num}>
                {p.market_value === null ? NO_VALUE : money(p.market_value)}
              </td>
              <td className={num + (p.unrealized_pnl === null ? "" : gain ? " text-gain" : " text-loss")}>
                {p.unrealized_pnl === null ? (
                  NO_VALUE
                ) : (
                  <>
                    {signed(p.unrealized_pnl)}
                    {p.unrealized_pnl_pct !== null && (
                      <div className="text-[11px]">{pct(p.unrealized_pnl_pct)}</div>
                    )}
                  </>
                )}
              </td>
              <td data-col="guard" className={cell}>
                <span
                  className={
                    "inline-flex whitespace-nowrap rounded-lg px-2 py-0.5 text-[11.5px] font-medium " +
                    PILL[g]
                  }
                >
                  {GUARD_LABEL[g]}
                </span>
                <Levels p={p} />
              </td>
            </tr>
          );
        })}
        {breachedLiveStops(positions).map((p) => (
          <tr key={`conflict:${p.ticker}:${p.account}`} data-order-conflict>
            <td
              colSpan={narrow ? 7 : 10}
              className="border-t border-warnBd bg-warnBg px-3.5 py-2.5 text-[11.5px] leading-[1.6] text-warnFg"
            >
              <b className="font-semibold">
                {p.ticker} · {p.account}
              </b>{" "}
              的止损 <b className="font-semibold">{money(p.stop!)}</b>
              {p.order_as_of ? `（挂单信息 ${p.order_as_of}）` : ""}
              标着已挂单，而现价 <b className="font-semibold">{money(p.price!)}</b>
              {/* Always, not only when present. Writing the date
                  conditionally makes the SHALL conditional, and the
                  misreading it guards against -- "the order broke" when
                  the real answer is "the quote is old" -- is worse with
                  no date at all than with an admitted gap. */}
              （报价日 {p.price_as_of ?? "不详"}）
              已经跌破它 —— 仓位却还在。可能是单子被撤了、成交了但没记录、
              或这个报价不是最新的。
            </td>
          </tr>
        ))}
      </tbody>
      <TotalsRow positions={positions} narrow={narrow} />
    </table>
  );
}

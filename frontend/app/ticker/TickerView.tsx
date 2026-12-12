import type { TickerHistory, TickerLotBasis } from "@/lib/api";
import { money, NO_VALUE, pct } from "../format";
import { monthTicks } from "../trend/monthTicks";
import { pctOf } from "./pct";

/**
 * One ticker: its closing prices, my fills against them, and a cost line.
 *
 * TWO BASES, ALWAYS BOTH. `acquisition` is what the positions page shows;
 * the cost line ends at the YEAR-TO-DATE basis, which starts from a
 * year-start market mark rather than anything anyone paid. On production
 * NVDA those are $33.87 and $188.62. Showing one and letting the reader
 * assume the other is the mistake this repository has already made, at a
 * cost of $17,100, so neither figure ever appears without its basis named.
 *
 * Markers are HTML, not SVG. The chart is stretched with
 * preserveAspectRatio="none" to fill its fluid card, and that distorts
 * polygon geometry -- the same triangle measured 1.67 aspect on desktop
 * against 0.79 at 390px. Shape is the buy/sell encoding, so the stretch
 * would destroy exactly what is being encoded, and no rendering test would
 * notice.
 */

const PAD = { left: 52, right: 14, top: 16, bottom: 28 };
const W = 700;
const H = 250;

/** Why a cost line is absent, in the reader's terms.
 *
 * Two reasons, never collapsed into one: they produce an identical-looking
 * chart and call for opposite actions -- one is "the ledger never recorded
 * how you built this", the other is "the ledger is there and does not add
 * up".
 */
const WHY_NO_LINE: Record<string, string> = {
  no_baseline: "账本里没有它的年初基准，画不出成本线。当成 0 起算会把整年的涨幅算成今年买出来的。",
  ledger_gap: "账本对不上账：回放末态的股数与库里的持股数不符，所以不画成本线。",
};

/** A percentage, or the dash that means the question has no answer.
 *
 * Sign is spelled out rather than left to colour alone: red and green sit
 * close together for a red-green colour-blind reader, and `tokens.ts` says
 * so where the categorical palette is defined. */
function pctText(value: number | null): string {
  // `pct` from ../format, not a second spelling of it: it already writes
  // the sign as U+2212 and rounds the magnitude, and a private copy here
  // is the shape of a defect this repository keeps hitting -- two
  // implementations of one rule, with the guard growing on only one.
  return value === null ? NO_VALUE : pct(value * 100);
}

/** Zero counts as a gain. Not a choice made here -- `AccountsTable` and
 *  `AccountDetail` already spell it `>= 0`, and picking the other side on
 *  this page would show the same 0 in two colours on two pages. */
const pctTone = (pct: number | null) =>
  pct === null ? "text-muted2" : pct >= 0 ? "text-gain" : "text-loss";

function Figure({
  label,
  value,
  pct,
  sub,
}: {
  label: string;
  value: string;
  /** `undefined` = this figure has no percentage at all (the ticker's own
   *  price, the fill count). `null` = it has one and the answer is a dash. */
  pct?: number | null;
  sub?: string;
}) {
  return (
    <div className="flex flex-col gap-[3px]" data-figure={label}>
      <span className="font-mono text-[10.5px] tracking-[.09em] text-muted2">{label}</span>
      <span className="font-mono text-[18px] font-semibold tabular-nums">{value}</span>
      {pct !== undefined ? (
        <span className={`font-mono text-[12px] font-semibold tabular-nums ${pctTone(pct)}`}>
          {pctText(pct)}
        </span>
      ) : null}
      {sub ? <span className="font-mono text-[10.5px] text-muted2">{sub}</span> : null}
    </div>
  );
}

function LotBases({
  lot,
  many,
  current,
}: {
  lot: TickerLotBasis;
  many: boolean;
  /** The last close, or null when nothing is priced. The numerator for both
   *  percentages -- and the reason they are computed here rather than in the
   *  parent: each one has to end up inside its own basis's cell. */
  current: number | null;
}) {
  const prefix = many ? `${lot.account} · ` : "";
  return (
    <>
      <Figure
        label={`${prefix}取得成本`}
        value={lot.acquisition === null ? "—" : money(lot.acquisition)}
        pct={pctOf(current, lot.acquisition)}
      />
      <Figure
        label={`${prefix}年初标记价基准`}
        value={lot.annual_basis === null ? "—" : money(lot.annual_basis)}
        pct={pctOf(current, lot.annual_basis)}
      />
    </>
  );
}

/** The fills table's columns, in order, each carrying its own alignment.
 *
 * Alignment travels with the NAME, not with the index. `PositionsTable`
 * decides by ordinal (`i >= 2 ? right : left`), written when index 2 was
 * permanently the share count; a column inserted at 2 later left the
 * header right-aligned over left-aligned cells, and jsdom, the row-height
 * measurement and the visual pass all missed it. A static test compares
 * this table column by column, which is the only shape that reaches it.
 */
const FILL_COLUMNS: {
  head: string;
  right: boolean;
  cell: (f: TickerHistory["fills"][number], colorOf: (a: string) => string) => React.ReactNode;
}[] = [
  { head: "日期", right: false, cell: (f) => f.day },
  {
    head: "账户",
    right: false,
    cell: (f, colorOf) => (
      <>
        <span
          data-fill-dot={f.account}
          className="mr-1.5 inline-block h-[7px] w-[7px] rounded-full align-baseline"
          style={{ background: colorOf(f.account) }}
        />
        {f.account}
      </>
    ),
  },
  { head: "方向", right: false, cell: (f) => (f.action === "buy" ? "买入" : "卖出") },
  { head: "股数", right: true, cell: (f) => f.shares.toFixed(4) },
  { head: "成交价", right: true, cell: (f) => money(f.price) },
  { head: "金额", right: true, cell: (f) => money(f.shares * f.price) },
];

const align = (right: boolean) => (right ? "text-right" : "text-left");

function FillsTable({
  fills,
  colorOf,
}: {
  fills: TickerHistory["fills"];
  colorOf: (account: string) => string;
}) {
  // Sorted here rather than trusted from the server. The two services
  // deploy independently, so "the endpoint already orders these" is a
  // premise this page may not hold. Array.prototype.sort is stable, which
  // is what keeps two fills on the same day in the order the server gave
  // them -- a secondary key would be a second, different answer.
  const ordered = [...fills].sort((a, b) =>
    a.day < b.day ? -1 : a.day > b.day ? 1 : 0,
  );

  return (
    // Six monospace columns do not fit a phone. The table scrolls inside
    // this box so the page itself never does.
    <div className="overflow-x-auto border-t border-hair">
      <table className="w-full min-w-[560px] tabular-nums">
        <thead>
          <tr className="bg-surface2">
            {FILL_COLUMNS.map((c) => (
              <th
                key={c.head}
                className={`border-b border-hair px-[18px] py-[7px] font-mono text-[10.5px] font-medium tracking-[.06em] whitespace-nowrap text-muted2 ${align(c.right)}`}
              >
                {c.head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ordered.map((f, i) => (
            <tr key={`${f.day}-${f.account}-${i}`} data-fill-row>
              {FILL_COLUMNS.map((c) => (
                <td
                  key={c.head}
                  className={`border-t border-hair2 px-[18px] py-[7px] font-mono text-[12px] whitespace-nowrap ${align(c.right)}`}
                >
                  {c.cell(f, colorOf)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TickerView({
  history,
  colorOf,
}: {
  history: TickerHistory;
  /** Account colour, handed in rather than derived here.
   *
   * `ringSegments` assigns colour by RANK, so a surface that builds its own
   * candidate set gets its own ranking: this page sees only the accounts
   * holding one ticker, and would give an account a colour the accounts
   * page does not. That exact defect has shipped here before. The caller
   * passes `accountRing(positions).colorOf`, the one shared builder. */
  colorOf: (account: string) => string;
}) {
  const { points, fills, lots } = history;
  const many = lots.length > 1;
  /** The last stored close. NOT necessarily today's -- a ticker nobody has
   *  fetched prices for in a week still has a last row, and a percentage
   *  reads as "right now" far more readily than a price does. Its date is
   *  therefore printed beside it. */
  const last = points.length ? points[points.length - 1] : null;

  const values = [
    ...points.map((p) => p.price),
    ...lots.flatMap((l) => l.steps.map((s) => s.value)),
    ...fills.map((f) => f.price),
  ];
  const top = values.length ? Math.max(...values) * 1.015 : 1;
  const bottom = values.length ? Math.min(...values) * 0.985 : 0;
  const span = top - bottom || 1;

  const x = (at: number) =>
    points.length < 2
      ? PAD.left
      : PAD.left + ((W - PAD.left - PAD.right) * at) / (points.length - 1);
  const y = (value: number) =>
    PAD.top + ((H - PAD.top - PAD.bottom) * (top - value)) / span;

  const runs: { at: number; price: number }[][] = [];
  points.forEach((p, i) => {
    if (!runs.length || p.break_before) runs.push([]);
    runs[runs.length - 1].push({ at: i, price: p.price });
  });

  // Positions come from the server, already fractional. Looking the date
  // up here is what put a Saturday step at the left edge and drew the cost
  // line backwards across the chart.
  const stepPath = (steps: TickerLotBasis["steps"]) => {
    const out: string[] = [];
    let last: number | null = null;
    steps.forEach(({ at: i, value }) => {
      if (last !== null) out.push(`${x(i).toFixed(1)},${y(last).toFixed(1)}`);
      out.push(`${x(i).toFixed(1)},${y(value).toFixed(1)}`);
      last = value;
    });
    if (last !== null) {
      out.push(`${x(points.length - 1).toFixed(1)},${y(last).toFixed(1)}`);
    }
    return out.join(" ");
  };

  if (history.no_prices) {
    return (
      <div className="rounded-[10px] border border-hair bg-surface">
        <div className="flex flex-wrap items-end gap-6 border-b border-hair px-[18px] py-4">
          <Figure label={history.ticker} value="—" />
          {lots.map((l) => (
            <LotBases key={l.account} lot={l} many={many} current={null} />
          ))}
        </div>
        <div className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg">
          这个区间里<b className="font-semibold">没有可画的价格</b> —— 这只票没有存下任何报价。
          要看它的走势，<b className="font-semibold">先把价格抓回来</b>。
          这里画不出图，不代表价格没有变动。
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-[10px] border border-hair bg-surface">
      <div className="flex flex-wrap items-end gap-6 border-b border-hair px-[18px] py-4 max-md:gap-3.5">
        <Figure
          label={history.ticker}
          value={last ? money(last.price) : "—"}
          sub={last ? `${last.day} 收盘` : undefined}
        />
        {lots.map((l) => (
          <LotBases key={l.account} lot={l} many={many} current={last?.price ?? null} />
        ))}
        <Figure label="成交" value={`${fills.length} 笔`} />
      </div>

      <div className="px-[18px] pb-1.5 pt-3.5">
        <div className="relative h-[250px] w-full max-md:h-[180px]">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            // Stretched to fill the fluid card. Nothing with a shape worth
            // preserving may live inside: see the module comment.
            preserveAspectRatio="none"
            role="img"
            aria-label={`${history.ticker} 的收盘价与我的成交`}
            className="h-full w-full"
          >
            {lots.map((lot) =>
              lot.steps.length ? (
                <polyline
                  key={lot.account}
                  data-cost-line={lot.account}
                  fill="none"
                  stroke={colorOf(lot.account)}
                  strokeWidth="1.6"
                  vectorEffect="non-scaling-stroke"
                  points={stepPath(lot.steps)}
                />
              ) : null,
            )}
            {runs.map((run, i) => (
              <polyline
                key={`p${i}`}
                data-price-line
                fill="none"
                stroke="var(--color-muted)"
                strokeWidth="1.75"
                vectorEffect="non-scaling-stroke"
                points={run
                  .map((r) => `${x(r.at).toFixed(1)},${y(r.price).toFixed(1)}`)
                  .join(" ")}
              />
            ))}
          </svg>

          {fills.map((fill, i) => (
            <i
              key={`${fill.day}-${fill.account}-${i}`}
              data-fill={fill.action}
              data-account={fill.account}
              className="pointer-events-none absolute block h-0 w-0 -translate-x-1/2 -translate-y-1/2 border-x-[4.5px] border-x-transparent"
              style={{
                left: `${((x(fill.at) / W) * 100).toFixed(3)}%`,
                top: `${((y(fill.price) / H) * 100).toFixed(3)}%`,
                ...(fill.action === "buy"
                  ? { borderBottom: `7.5px solid ${colorOf(fill.account)}` }
                  : { borderTop: `7.5px solid ${colorOf(fill.account)}` }),
              }}
            />
          ))}

          {/* The same rule the trend page uses, imported rather than
              restated: one implementation of "where do month labels go". */}
          {monthTicks(
            points.map((p) => ({
              day: p.day,
              portfolio: 0,
              benchmarks: {},
              break_before: p.break_before,
            })),
          ).map((tick) => (
            <span
              key={tick.index}
              data-month-tick
              className="pointer-events-none absolute bottom-0 -translate-x-1/2 font-mono text-[10px] text-muted2"
              style={{ left: `${((x(tick.index) / W) * 100).toFixed(3)}%` }}
            >
              {tick.label}
            </span>
          ))}
        </div>
      </div>

      {fills.length > 0 && <FillsTable fills={fills} colorOf={colorOf} />}

      <div className="border-t border-hair px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-muted">
        成本线是<b className="font-semibold text-ink">年初标记价基准</b>，
        <b className="font-semibold text-ink">不是取得成本</b> ——
        起点是该仓位在年初的状态，而那个价是年末结单上的市价标记，不是谁付过的钱。
        横轴按<b className="font-semibold text-ink">交易日</b>等距，
        <b className="font-semibold text-ink">距离不代表时长</b>。
        {last && (
          <>
            {" "}
            两个百分比都是<b className="font-semibold text-ink">价格回报，不含股息</b> ——
            这只票若有派息，<b className="font-semibold text-ink">真实回报高于</b>这两个数。
          </>
        )}
        {fills.length === 0 && (
          <>
            {" "}
            本区间内<b className="font-semibold text-ink">没有成交</b>。
          </>
        )}
      </div>

      {lots
        .filter((l) => l.unavailable)
        .map((l) => (
          <div
            key={l.account}
            data-no-line={l.unavailable!}
            className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg"
          >
            <b className="font-semibold">{l.account}</b>：
            {WHY_NO_LINE[l.unavailable!] ?? "画不出成本线。"}
          </div>
        ))}
    </div>
  );
}

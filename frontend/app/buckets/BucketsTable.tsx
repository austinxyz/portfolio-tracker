import Link from "next/link";

import type { Position } from "@/lib/api";
import type { AccountMoney } from "../accounts/money";
import { money, pct, signed, NO_VALUE } from "../format";
import { GroupStampLine } from "../groupStamps";
import { ringSegments } from "../palette";
import { Ring } from "../Ring";
import { BUCKET_LABELS, type BucketSummary } from "./summary";

/**
 * One row per bucket that holds something, largest first.
 *
 * Columns match the accounts table, in the same order: a bucket is the
 * other grouping dimension over the same holdings, and a reader who
 * learned one table should not have to learn the other. Only what cannot
 * be shared differs — an account has a tax type, a bucket has a link that
 * filters the positions page.
 *
 * The unclassified line is NOT one of these rows. It sits below a rule,
 * carries no share, and is styled with the amber the console already uses
 * for a stale quote — something to attend to, not something broken. A
 * bucket called 其他 would read as an ordinary bucket, and then nobody
 * would ever go and file what is in it.
 */

/**
 * One entry per column, matching the accounts table's shape. Two parallel
 * lists (names plus a RIGHT set) are two places to forget, and an index
 * rule has already shipped a header right-aligned over left-aligned cells
 * here the moment a column moved.
 *
 * 今年 carries its basis for the same reason it does over there: the word
 * names a TIME WINDOW, not a basis, so a reader takes it for the 未实现
 * beside it -- and those two differ by $17,100 on EBAY in production.
 */
const HEADS: { label: string; right?: boolean; basis?: string }[] = [
  { label: "桶" },
  { label: "持仓", right: true },
  { label: "市值", right: true },
  // Beside 市值, exactly as on the accounts page. Measured on the real
  // table at 375px: last-but-one it starts at 661px against 375px of
  // visible width, i.e. off screen; here it lands inside it. The two
  // grouped views share one column order on purpose.
  { label: "今年", right: true, basis: "对年初市价" },
  { label: "占比", right: true },
  { label: "成本", right: true },
  { label: "当日", right: true, basis: "对昨收" },
  { label: "未实现", right: true, basis: "对成本" },
  { label: "" },
];

/** `—` for a figure that could not be computed. Zero is a number the owner
 *  could act on; the absence of a quote is not, and the two must not look
 *  alike. */
const amount = (n: number | null) => (n === null ? NO_VALUE : money(n));

/**
 * The day cell for one grouped row.
 *
 * Two lines at most: measured, a third makes the row 52px against the
 * table's 46px, and only the rows that have it. The count of positions
 * with no comparable day rides on the caption instead — it still has to be
 * said somewhere, because an incomparable position contributes zero either
 * way and "skipped" and "added as zero" print the same amount.
 */
function DayCell({
  dayChange,
  dayPct,
  className,
}: {
  dayChange: number | null;
  dayPct: number | null;
  className: string;
}) {
  return (
    <td
      data-col="day"
      className={
        className +
        (dayChange === null ? "" : dayChange >= 0 ? " text-gain" : " text-loss")
      }
    >
      {dayChange === null ? NO_VALUE : signed(dayChange)}
      {dayPct !== null && <div className="text-[11px] font-normal">{pct(dayPct)}</div>}
    </td>
  );
}

/** The six columns every grouped row shares, in the shared order. */
function MoneyCells({
  m,
  share,
  // MUST be destructured, not only declared in the type. The same slip one
  // component over stayed silent because a global named `alert` exists and
  // a function is always truthy; there is no global `year`, so tsc caught
  // this one immediately.
  year,
  num,
}: {
  m: AccountMoney;
  /** Null on the unclassified line: it is not one of the seven, and a share
   *  of the total would put it on the same footing as them. */
  share: number | null;
  /** This year. Rendered HERE rather than by the caller so the column's
   *  position is decided once: three call sites each placing their own cell
   *  is three chances to put it somewhere different. */
  year: number | null;
  num: string;
}) {
  return (
    <>
      <td className={num} data-col="count">
        {m.count}
      </td>
      <td className={num} data-col="value">
        {amount(m.value)}
        {/* Attached to 市值: what a missing quote does is understate this
            number. */}
        {m.missing > 0 && (
          <div className="text-[11px] font-normal text-warn-fg" data-col="missing">
            {m.missing} 个缺报价
          </div>
        )}
      </td>
      <td
        className={num + (year === null || year === 0 ? "" : year > 0 ? " text-gain" : " text-loss")}
        data-col="year"
      >
        {year === null ? NO_VALUE : year === 0 ? money(0) : signed(year)}
      </td>
      <td className={num + " text-muted"} data-col="share">
        {share === null ? NO_VALUE : `${share.toFixed(1)}%`}
      </td>
      <td className={num} data-col="basis">
        {amount(m.basis)}
      </td>
      <DayCell dayChange={m.dayChange} dayPct={m.dayPct} className={num} />
      <td
        className={
          num +
          (m.unrealized === null || m.unrealized === 0
            ? ""
            : m.unrealized > 0
              ? " text-gain"
              : " text-loss")
        }
        data-col="unrealized"
      >
        {/* Rendered exactly as the accounts table does it, down to the flat
            case: "+$0.00" reads as a claim that something rose by nothing. */}
        <span>
          {m.unrealized === null
            ? NO_VALUE
            : m.unrealized === 0
              ? money(0)
              : signed(m.unrealized)}
        </span>
        <div className="text-[11px] font-normal text-muted" data-col="pct">
          {m.pct === null ? NO_VALUE : pct(m.pct)}
        </div>
      </td>
    </>
  );
}

export function BucketsTable({
  summary,
  positions,
}: {
  summary: BucketSummary;
  /** The rows the summary was folded from. Only the caption needs them —
   *  it reports which days they are priced and compared on. */
  positions: Position[];
}) {
  const { buckets, classifiedValue, unclassified, unclassifiedYear, yearTotal, all } = summary;
  // The same fixed height the accounts table uses. Letting padding decide
  // put this table at 60px against that one's 46px — each even in itself,
  // but two different tables to read. Row height is part of "the same
  // table"; the day cell's two lines fit inside 46px (measured).
  const cell = "h-[46px] border-b border-hair2 px-3.5 text-[13px]";
  // nowrap: money that wraps costs a line, and a wrapped figure grew
  // one row to 56px against the table's 46px.
  const num = cell + " whitespace-nowrap text-right font-mono text-[13px] tabular-nums";
  const warnCell = "h-[46px] border-t-2 border-warnBd px-3.5 text-[13px]";
  const totalCell = "h-[46px] px-3.5 text-[13px]";

  // The ring's groups, and with them the colours. The SEVEN only.
  //
  // Unclassified is not a candidate: it is not one of the seven, it carries
  // no share in the column above, and it wears the warn palette rather than
  // a categorical colour. Letting it in would give it an arc the table says
  // it does not have, and would consume a colour nothing wears.
  //
  // It is appended after the seven and never participates in this ordering,
  // which is why the overview's bucket ring -- drawn to a different
  // denominator -- still lands on the same colours.
  const ring = ringSegments(
    buckets
      .filter((b) => b.value !== null)
      .map((b) => ({ key: b.bucket, value: b.value as number })),
  );
  const drawn = new Set(
    buckets.filter((b) => b.value !== null).map((b) => b.bucket),
  );

  return (
    <div className="flex min-w-0 flex-col">
      <div className="min-w-0 overflow-x-auto">
        <table
          className="w-full table-fixed border-separate border-spacing-0"
          style={{ minWidth: 760 }}
        >
          <GroupStampLine
            positions={positions}
            shareNote={
              `占比为该桶已定价市值 ÷ 七桶已定价市值（${money(classifiedValue)}）` +
              // Two figures, never one: the shares are of the seven, so a single
              // total would be the denominator of nothing on this page.
              (unclassified.count > 0 ? ` · 未分类 ${amount(unclassified.value)}` : "")
            }
          />
          <colgroup>
            {/* One per column, and a test counts them against HEADS: a
                colgroup short by one silently shifts every width after the
                gap onto the wrong column. */}
            <col className="w-[16%]" />
            <col className="w-[7%]" />
            <col className="w-[12%]" />
            <col className="w-[12%]" />
            <col className="w-[8%]" />
            <col className="w-[11%]" />
            <col className="w-[11%]" />
            <col className="w-[11%]" />
            <col className="w-[12%]" />
          </colgroup>
          <thead>
            <tr>
              {HEADS.map((h, i) => (
                <th
                  key={h.label || `pad-${i}`}
                  className={
                    "sticky top-0 z-[2] h-[42px] border-b border-hair bg-surface2 px-3.5 " +
                    "font-mono text-[11px] font-medium tracking-[.09em] text-muted " +
                    (h.right ? "text-right" : "text-left")
                  }
                >
                  {h.label}
                  {h.basis ? (
                    <span
                      data-basis
                      className="mt-[3px] block text-[9.5px] font-normal tracking-normal text-muted2"
                    >
                      {h.basis}
                    </span>
                  ) : null}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {buckets.map((b) => (
              <tr key={b.bucket} data-bucket-row={b.bucket}>
                <td className={cell}>
                  <span className="flex min-w-0 items-center gap-2.5">
                    {/* The dot IS the legend -- the ring below carries none.
                        Absent when this bucket has no arc, so it never points
                        at something that is not drawn. */}
                    {drawn.has(b.bucket) ? (
                      <span
                        data-dot
                        className="size-[9px] flex-none rounded-[3px]"
                        style={{ background: ring.colorOf(b.bucket) }}
                      />
                    ) : (
                      <span className="size-[9px] flex-none" />
                    )}
                    <span className="min-w-0 truncate">
                      <Link
                        href={`/buckets?bucket=${b.bucket}`}
                        className="font-medium text-ink hover:text-brand"
                      >
                        {b.label}
                      </Link>{" "}
                      <span className="font-mono text-[11px] text-muted2">{b.bucket}</span>
                    </span>
                  </span>
                </td>
                <MoneyCells m={b} share={b.share} year={b.year} num={num} />
                <td className={cell + " text-[12px]"}>
                  <Link
                    href={`/positions?bucket=${b.bucket}`}
                    className="text-brand hover:underline"
                  >
                    在持仓页筛选 {b.label} →
                  </Link>
                </td>
              </tr>
            ))}

            {/* Rendered only when there IS something unfiled. A standing
                "0 个未分类" row reads as an instruction to go and do something,
                every time the page is opened. */}
            {/* Held unbucketed positions OR unbucketed P&L. The second half
                is not an edge case -- production's nine unbucketed lots are
                all closed, so the count alone is 0 and this row, and the
                money in it, disappeared entirely. */}
            {(unclassified.count > 0 || unclassifiedYear !== null) && (
              <tr data-unclassified className="bg-warnBg">
                <td className={warnCell + " font-medium text-warnFg"}>
                  <span className="flex min-w-0 items-center gap-2.5">
                    {/* No dot: unclassified is not one of the seven, has no
                        share in the column above, and no arc below. */}
                    <span className="size-[9px] flex-none" />
                    <span className="min-w-0 truncate">{unclassified.count} 个未分类</span>
                  </span>
                </td>
                <MoneyCells
                  m={unclassified}
                  share={null}
                  year={unclassifiedYear}
                  num={warnCell + " whitespace-nowrap text-right font-mono tabular-nums"}
                />
                <td className={warnCell + " text-[12px]"}>
                  <Link href="/positions?bucket=none" className="text-warnFg underline">
                    看看是哪{unclassified.count === 1 ? "个" : "几个"} →
                  </Link>
                </td>
              </tr>
            )}

            <tr className="bg-surface2 font-medium">
              <td className={totalCell}>合计</td>
              <MoneyCells
                m={all}
                share={classifiedValue ? 100 : null}
                year={yearTotal}
                num={totalCell + " whitespace-nowrap text-right font-mono tabular-nums"}
              />
              {/* The endpoint's own total, not a sum of the rows. A summed
                  total always agrees with its own parts and so cannot show
                  a bucket that never reached the cut. */}
              <td
                className={
                  totalCell +
                  " whitespace-nowrap text-right font-mono tabular-nums" +
                  (yearTotal === null || yearTotal === 0
                    ? ""
                    : yearTotal > 0
                      ? " text-gain"
                      : " text-loss")
                }
                data-col="year-total"
              >
                {yearTotal === null ? NO_VALUE : yearTotal === 0 ? money(0) : signed(yearTotal)}
              </td>
              {/* The two-figure split moved to the caption: in a 13%-wide column
                  it wrapped to three lines and made this row 89px against the
                  table's 46px. */}
              <td className={totalCell} />
            </tr>
          </tbody>
        </table>
      </div>

      {/* Outside the table's horizontal scroller: inside it the ring would
          be centred in 760px of scroll width and push the page sideways on
          a narrow screen. The table scrolling on its own is existing
          behaviour and stays. */}
      <div
        data-ring="buckets"
        className="flex flex-col items-center gap-3.5 border-t border-hair px-5 py-6"
      >
        <div className="self-start font-mono text-[10.5px] tracking-[.09em] text-muted">
          按市值占比
        </div>
        <Ring
          segments={ring.segments.map((s) => ({
            key: s.key,
            label: BUCKET_LABELS[s.key] ?? s.key,
            share: classifiedValue ? (s.value / classifiedValue) * 100 : 0,
            color: s.color,
          }))}
          size={280}
          centerLabel="七桶市值"
          centerValue={money(classifiedValue)}
          className="max-md:h-[200px] max-md:w-[200px]"
        />
        {/* This page's third statement of a denominator, and the only one a
            reader cannot derive: the overview's bucket ring divides by every
            account, so the two are drawn to different proportions on
            purpose. Saying so is what keeps them from reading as a
            contradiction. No JSX line break inside a sentence: a newline
            between two Chinese clauses renders as a stray space. */}
        <div
          data-ring-denominator
          className="max-w-[520px] text-center text-[11.5px] text-muted"
        >
          占比的分母是<b className="font-semibold text-ink">七桶的已定价市值</b>（{money(classifiedValue)}），与上表「占比」那一列相同。{unclassified.count > 0 && (
            <>未分类不在七桶之内，所以没有弧，也没有圆点。</>
          )}<b className="font-semibold text-ink">总览</b>那个桶环的分母是全部账户，因此比例不同。
        </div>
      </div>
    </div>
  );
}

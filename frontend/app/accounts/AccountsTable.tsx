import Link from "next/link";

import type { Account, AnnualPerformance, Position } from "@/lib/api";
import { money, pct, signed, NO_VALUE } from "../format";
import { present } from "../overview/reconcile";
import { groupByAccount, accountMoney } from "./money";
import { TAX_LABEL } from "./tax";
import { GroupStampLine } from "../groupStamps";
import { accountRing } from "./money";
import { Ring } from "../Ring";

/**
 * One row per account, in the order GET /api/accounts gave them.
 *
 * The row order is the backend's `order_by(Account.name)`. The frontend
 * does not re-sort: two orderings drift apart eventually, and there is no
 * ordering criterion the console knows that the database does not.
 */

// Same names and the same order as the buckets table, plus the one thing
// only an account has. Two views of the same holdings should not make the
// reader learn two tables.
/**
 * One entry per column, carrying its own label, alignment and basis.
 *
 * Replaces a names array plus a RIGHT set. Two parallel lists are two places
 * to forget, and PositionsTable has already shipped the failure this shape
 * prevents -- an index rule right-aligned a text column's header over
 * left-aligned cells the moment a column was inserted.
 *
 * BASIS BELONGS ON THE HEADER. Four of these columns are P&L against four
 * different things. 当日 and 未实现 have always named their own (「当日」
 * says which day inside the word itself); 今年 does NOT -- it names a TIME
 * WINDOW, so a reader takes it for the same basis as the 未实现 next to it.
 * Those two differ by $17,100 on EBAY in production. A footnote under the
 * table is further from the number than the group heading this project
 * already moved the basis off.
 */
const HEADS: { label: string; right?: boolean; basis?: string }[] = [
  { label: "账户" },
  { label: "持仓", right: true },
  { label: "市值", right: true },
  { label: "今年", right: true, basis: "对年初市价" },
  { label: "占比", right: true },
  { label: "成本", right: true },
  { label: "当日", right: true, basis: "对昨收" },
  { label: "未实现", right: true, basis: "对成本" },
  { label: "税务类型" },
  { label: "报税用已实现", right: true, basis: "对取得成本 · 仅应税" },
];

export function TaxPill({ taxType }: { taxType: string }) {
  const label = TAX_LABEL[taxType];
  return (
    <span
      data-tax-pill
      className="inline-flex items-center gap-1.5 rounded-lg bg-page px-2 py-0.5 text-[11.5px] font-medium text-[#475569]"
    >
      {label && <span>{label}</span>}
      {/* The stored value, always. A tax_type this build has no label for
          still has to be readable — it is what create_account was given. */}
      <span className="font-mono text-[10.5px] text-muted2">{taxType}</span>
    </span>
  );
}

/** The URL that opens an account's panel. One place, so the table and any
 *  future caller cannot spell the parameter differently. */
export function accountHref(name: string): string {
  return `/accounts?${new URLSearchParams({ account: name })}`;
}

export function AccountsTable({
  accounts,
  positions,
  annual,
  selected,
}: {
  accounts: Account[];
  positions: Position[];
  /**
   * This year, per account. An Error when /annual refused, null before it
   * has been fetched -- and possibly a response that predates `by_account`
   * entirely, because the two halves of this app deploy separately.
   */
  annual: AnnualPerformance | Error | null;
  /** The account named by `?account=`. A name matching nothing selects
   *  nothing rather than erroring — the URL is external input. */
  selected?: string;
}) {
  const byAccount = groupByAccount(positions);
  // `present` is imported rather than rewritten. The failure across this
  // boundary is a MISSING KEY, not a null: `undefined !== null` is true, so
  // a null check feeds it into arithmetic and prints NaN while the declared
  // type keeps tsc quiet. Guarding here and reading the fields raw
  // elsewhere is one rule with two implementations, which is exactly how
  // "−$NaN" reached the annual card during a partial deploy.
  const annualByAccount =
    annual instanceof Error || annual === null || !Array.isArray(annual.by_account)
      ? null
      : new Map(annual.by_account.map((g) => [g.name, g]));
  // Every position on the page, through the same helper the rows use, so a
  // row and the total containing it cannot disagree about what a missing
  // quote does.
  const total = accountMoney(positions);
  // The share denominator: priced market value only. An unquoted position
  // in the denominator makes the shares add up to less than 100%.
  const pricedTotal = total.value ?? 0;
  /** This year for one account, or null when the figure is not available. */
  const yearOf = (name: string): number | null => {
    const g = annualByAccount?.get(name);
    return g && present(g.total) ? g.total : null;
  };

  /** Realised for tax. Null on a tax-free account -- NOT ZERO. Zero is a
   *  claim this account made no taxable disposals; on a Roth the question
   *  does not arise at all. */
  const taxOf = (a: Account): number | null => {
    if (a.tax_type !== "taxable") return null;
    const g = annualByAccount?.get(a.name);
    return g && present(g.taxable_realized) ? g.taxable_realized : null;
  };

  const amountOrDash = (n: number | null) =>
    n === null ? NO_VALUE : n === 0 ? money(0) : signed(n);
  const toneOf = (n: number | null) =>
    n === null || n === 0 ? "" : n > 0 ? " text-gain" : " text-loss";

  /** The endpoint's own totals. Deliberately not a sum of the rows. */
  const annualTotal =
    annual instanceof Error || annual === null || !present(annual.total)
      ? null
      : annual.total;
  const taxableTotal =
    annual instanceof Error || annual === null || !present(annual.taxable_realized)
      ? null
      : annual.taxable_realized;

  const totalCell = "h-[46px] border-b border-hair2 px-3.5";
  const totalNum = totalCell + " text-right font-mono text-[12.5px] tabular-nums";

  // The ring's groups, and with them the colours. Derived once here rather
  // than per row, because the ORDER decides the colours -- see palette.ts.
  //
  // Grouped over the POSITIONS, not over the accounts response, and that
  // difference is load-bearing. An account holding nothing is a real row
  // here and reports value 0 (holding nothing really is zero, unlike an
  // account whose holdings could not be priced, which reports null) -- but
  // the overview is built from the positions response and cannot see it at
  // all. Letting it in makes it a CANDIDATE FOR A COLOUR: production sits
  // at eight accounts against seven colours, so one empty account was
  // enough to fold a real account into the remainder here while the
  // overview still drew it in cat7. Same account, two colours, on two
  // pages whose whole contract is that it has one.
  const candidates = accounts
    .map((a) => ({ key: a.name, value: byAccount.get(a.name)?.value ?? null }))
    .filter((g): g is { key: string; value: number } => g.value !== null);
  // The one shared builder. Handing `ringSegments` a set assembled here
  // is what let two surfaces disagree about an account's colour before.
  const ring = accountRing(positions);
  // Which rows have an arc to point at. Not "is it priced": that is true of
  // an account holding nothing, which has no arc.
  const drawn = new Set(candidates.map((c) => c.key));

  return (
    <div className="flex min-w-0 flex-col">
      <div className="min-w-0 overflow-x-auto">
        <table
          className="w-full table-fixed border-separate border-spacing-0"
          style={{ minWidth: 700 }}
        >
          {/* table-fixed splits six columns evenly, which leaves the name
              column too narrow: "Chase 个人应税账户" wrapped to two lines and
              grew only those rows to 49px. Widths are declared here so the
              row height is a property of the table, not of the data in it. */}
          <GroupStampLine
            positions={positions}
            shareNote="占比为该账户已定价市值 ÷ 全部账户已定价市值"
          />
          <colgroup>
            <col className="w-[17%]" />
            <col className="w-[10%]" />
            <col className="w-[6%]" />
            <col className="w-[11%]" />
            <col className="w-[7%]" />
            <col className="w-[10%]" />
            <col className="w-[9%]" />
            <col className="w-[10%]" />
            <col className="w-[10%]" />
            <col className="w-[10%]" />
          </colgroup>
          <thead>
            <tr>
              {HEADS.map((h) => (
                <th
                  key={h.label}
                  className={
                    "sticky top-0 z-[2] h-[42px] border-b border-hair bg-surface2 px-3.5 " +
                    "font-mono text-[11px] font-medium tracking-[.09em] text-muted " +
                    // The column carries its own alignment, so inserting one
                    // cannot shift the rule off by one.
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
            {accounts.map((a) => {
              // An account the positions endpoint never mentions holds nothing;
              // accountMoney([]) is the zero case, not the unknowable one.
              const m = byAccount.get(a.name) ?? accountMoney([]);
              const on = a.name === selected;
              const cell = "h-[46px] border-b border-hair2 px-3.5" + (on ? " bg-sel" : "");
              const num = cell + " text-right font-mono text-[12.5px] tabular-nums";
              const amount = (n: number | null) => (n === null ? NO_VALUE : money(n));
              return (
                <tr key={a.id} data-account-row={a.name} className={on ? "bg-sel" : ""}>
                  <td className={cell}>
                    <Link href={accountHref(a.name)} className="flex min-w-0 items-center gap-2.5">
                      {/* The dot IS the legend. It appears only when this
                          account has an arc: an account holding shares none of
                          which could be priced gets a row but no arc, and a dot
                          beside it would point at something that is not drawn.
                          The blank keeps the names aligned down the column. */}
                      {!drawn.has(a.name) ? (
                        <span className="size-[9px] flex-none" />
                      ) : (
                        <span
                          data-dot
                          className="size-[9px] flex-none rounded-[3px]"
                          style={{ background: ring.colorOf(a.name) }}
                        />
                      )}
                      {/* title carries the full name: an account's name is its
                          identity here (the API hands out no ids), so a
                          truncated one still has to be recoverable. */}
                      <span
                        data-account-name
                        title={a.name}
                        className="block min-w-0 truncate font-medium text-[13px]"
                      >
                        {a.name}
                      </span>
                    </Link>
                  </td>
                  {/* position_count comes from the accounts endpoint's outer
                      join, so it is right even for an account with no rows in
                      the positions response. */}
                  <td className={num} data-col="count">
                    {a.position_count}
                  </td>
                  <td className={num}>
                    <span data-col="value">{amount(m.value)}</span>
                    {/* Attached to 市值 rather than to 未实现: what a missing
                        quote does is understate this number. Two lines here
                        and two in 未实现 also keeps every row at the 46px the
                        positions table uses — a third stacked line pushed the
                        row to 53px and only the flagged rows grew. */}
                    {m.missing > 0 && (
                      <div className="text-[11px] font-normal text-warn-fg" data-col="missing">
                        {m.missing} 个缺报价
                      </div>
                    )}
                  </td>
                  <td className={num + toneOf(yearOf(a.name))}>
                    <span data-col="year">{amountOrDash(yearOf(a.name))}</span>
                  </td>
                  <td className={num + " text-muted"} data-col="share">
                    {/* Of every account's PRICED market value. The buckets page
                        has a share too, over a different denominator (the seven
                        buckets), which is why both pages say what theirs is. */}
                    {pricedTotal === 0 || m.value === null
                      ? NO_VALUE
                      : `${((m.value / pricedTotal) * 100).toFixed(1)}%`}
                  </td>
                  <td className={num} data-col="basis">
                    {amount(m.basis)}
                  </td>
                  {/* Same rule as the bucket rows, through the same helper:
                      a position with no comparable day is not a zero. The
                      count below is the only thing that distinguishes
                      skipping it from adding it as zero. */}
                  <td
                    data-col="day"
                    className={
                      num +
                      (m.dayChange === null
                        ? ""
                        : m.dayChange >= 0
                          ? " text-gain"
                          : " text-loss")
                    }
                  >
                    {m.dayChange === null ? NO_VALUE : signed(m.dayChange)}
                    {/* Three lines wherever a group has all three, and those rows
                        measure 52px against the table's 46px. Measured, not
                        assumed: the note is 111px of text against 63px of inner
                        column width, so sharing the percentage's line wraps it,
                        and widening the column enough would take a fifth of the
                        table. The note stays because it is the ONLY observable
                        difference between skipping an incomparable position and
                        adding it as zero. */}
                    {m.dayPct !== null && (
                      <div className="text-[11px] font-normal">{pct(m.dayPct)}</div>
                    )}
                  </td>
                  <td
                    className={
                      num +
                      (m.unrealized === null || m.unrealized === 0
                        ? ""
                        : m.unrealized > 0
                          ? " text-gain"
                          : " text-loss")
                    }
                  >
                    {/* A zero gain is not a gain of zero in the "+" sense —
                        the design source writes it as a plain $0.00, and a
                        "+$0.00" on a brand-new account reads as a claim. */}
                    <span data-col="unrealized">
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
                  <td className={cell}>
                    <TaxPill taxType={a.tax_type} />
                  </td>
                  <td className={num + toneOf(taxOf(a))}>
                    {/* Tax-free: the question does not apply, so an em dash.
                        `$0.00` would be a CLAIM -- that this account realised
                        zero for tax -- and a taxable account really can make
                        that claim, which is why both forms exist. */}
                    <span data-col="taxable">{amountOrDash(taxOf(a))}</span>
                  </td>
                </tr>
              );
            })}

            {/* The buckets table has always had one. Rows without a total leave
                the reader adding a column by eye, and getting it wrong quietly. */}
            <tr className="bg-surface2 font-medium">
              <td className={totalCell}>合计</td>
              <td className={totalNum} data-col="count">
                {accounts.reduce((n, a) => n + a.position_count, 0)}
              </td>
              <td className={totalNum} data-col="value">
                {total.value === null ? NO_VALUE : money(total.value)}
                {total.missing > 0 && (
                  <div className="text-[11px] font-normal text-warn-fg" data-col="missing">
                    {total.missing} 个缺报价
                  </div>
                )}
              </td>
              <td className={totalNum + toneOf(annualTotal)} data-col="year-total">
                {amountOrDash(annualTotal)}
              </td>
              <td className={totalNum + " text-muted"} data-col="share">
                {pricedTotal === 0 ? NO_VALUE : "100.0%"}
              </td>
              <td className={totalNum} data-col="basis">
                {total.basis === null ? NO_VALUE : money(total.basis)}
              </td>
              <td
                data-col="day"
                className={
                  totalNum +
                  (total.dayChange === null
                    ? ""
                    : total.dayChange >= 0
                      ? " text-gain"
                      : " text-loss")
                }
              >
                {total.dayChange === null ? NO_VALUE : signed(total.dayChange)}
                {total.dayPct !== null && (
                  <div className="text-[11px] font-normal">{pct(total.dayPct)}</div>
                )}
              </td>
              <td
                className={
                  totalNum +
                  (total.unrealized === null || total.unrealized === 0
                    ? ""
                    : total.unrealized > 0
                      ? " text-gain"
                      : " text-loss")
                }
                data-col="unrealized"
              >
                {total.unrealized === null
                  ? NO_VALUE
                  : total.unrealized === 0
                    ? money(0)
                    : signed(total.unrealized)}
              </td>
              {/* Taken from the endpoint's own totals, NOT summed from the
                  rows above. Summing here would make the totals agree with
                  the rows by construction and leave nothing to notice a lot
                  that never reached a group -- which is the one failure this
                  whole feature is guarded against. */}
              <td className={totalCell} />
              <td className={totalNum + toneOf(taxableTotal)} data-col="taxable-total">
                {amountOrDash(taxableTotal)}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* WHICH HOLDINGS each half of this table counts, because the two
          halves do not count the same ones and adjacent columns invite the
          reader to subtract. list_positions defaults to active lots, so
          市值 / 成本 / 未实现 see only what is held now; the year columns
          include lots emptied during the year -- fourteen of them in
          production. Placed here rather than in a column header on purpose:
          the header says what a figure is measured AGAINST, this says which
          ROWS went into it, and they are different questions. */}
      <p data-note="population" className="mt-2 text-[11px] leading-[1.6] text-muted">
        「今年」与「报税用已实现」含年内已清空的持仓；市值 / 成本 / 未实现只含当前持仓 ——
        两组数不能互相验算。
      </p>

      {/* The ring, outside the table's horizontal scroller.
          Inside it the ring would be centred in 700px of scroll width and
          push the page sideways on a narrow screen; the table scrolling on
          its own is existing behaviour and stays. */}
      <div
        data-ring="accounts"
        className="flex flex-col items-center gap-3.5 border-t border-hair px-5 py-6"
      >
        <div className="self-start font-mono text-[10.5px] tracking-[.09em] text-muted">
          按市值占比
        </div>
        <Ring
          segments={ring.segments.map((s) => ({
            key: s.key,
            label: s.key,
            share: pricedTotal === 0 ? 0 : (s.value / pricedTotal) * 100,
            color: s.color,
          }))}
          size={280}
          centerLabel="总市值"
          centerValue={money(pricedTotal)}
          className="max-md:h-[200px] max-md:w-[200px]"
        />
        {/* Each ring on this console states its own denominator. This one
            and the share column above it are the same question; the
            buckets page's ring is a different one, and the only thing
            keeping them from reading as a contradiction is both saying
            which they answered. No JSX line break inside a sentence: a
            newline between two Chinese clauses renders as a stray space. */}
        <div
          data-ring-denominator
          className="max-w-[520px] text-center text-[11.5px] text-muted"
        >
          占比的分母是<b className="font-semibold text-ink">全部账户的已定价市值</b>（{money(pricedTotal)}），与上表「占比」那一列相同。缺报价的持仓不进分子也不进分母，所以没有弧，也没有圆点。
        </div>
      </div>
    </div>
  );
}

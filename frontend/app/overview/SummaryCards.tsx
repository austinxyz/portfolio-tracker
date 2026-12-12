import type { AnnualPerformance, PortfolioSummary } from "@/lib/api";
import { NO_VALUE, money, pct, signed } from "../format";
import { DayStamp } from "./DayStamp";
import { present, reconcile } from "./reconcile";

/**
 * THREE groups, and each group is its measuring basis. The grouping is not
 * layout — it is the only thing on screen saying these numbers answer
 * different questions.
 *
 *   当前     against COST. What each holding has done since it was bought.
 *   2026 年度 against the MARK ON JANUARY 1. What this year did.
 *   报税用    against the ACQUISITION COST recorded per sale. What has been
 *            realised for tax, taxable accounts only.
 *
 * A position bought at 20, marked at 100 on Jan 1 and sold at 80: the first
 * says +60 a share, the second says −20. Both are right about their own
 * question.
 *
 * The third group was split out after production verification, and the
 * reason is worth keeping. The taxable card started inside the annual group,
 * computed from the year-start mark, carrying a disclosure that read "on a
 * year-start mark rather than an acquisition cost" — wording that only makes
 * sense if the card is on an acquisition basis. The number said one thing
 * and the text said another, and nothing showed it, because the two bases
 * produced identical figures on every position. Once the broker's cost
 * figures reached EBAY they came apart by about $17,100.
 *
 * So: if a card moves between these groups, its basis changes with it. That
 * is the trap this comment exists to keep shut.
 *
 * The missing-quote warning is not in the design source. The backend counts
 * positions it could not price and its own comment insists a caller check
 * that count before treating the totals as complete: a nonzero count means
 * the totals UNDERSTATE the portfolio, not that those positions are worth
 * nothing.
 */

function Card({
  id,
  label,
  value,
  basis,
  hint,
  warn,
  tone,
  hintTestId,
}: {
  /** Which card this is, for scoping assertions to one card. The row is
   * flat, so there is no group element left to scope to, and "the card
   * containing this label" breaks the moment two cards share a word. */
  id: string;
  label: string;
  value: string;
  /**
   * What this number is measured against.
   *
   * Used to be carried by a group heading above a row of cards. The row is
   * now flat, so the basis rides on the card itself -- the requirement was
   * never "group them", it was "the reader can tell what each figure is
   * measured against". Two of these cards are realised P&L on two different
   * bases, and in production they were equal on every position until EBAY
   * got its broker cost and they diverged by $17,100.
   */
  basis: React.ReactNode;
  /** Anything the basis line does not already say -- a warning, a split,
   * a count. Omitted rather than repeating the basis. */
  hint?: React.ReactNode;
  warn?: boolean;
  tone?: "gain" | "loss";
  hintTestId?: string;
}) {
  return (
    <div data-card={id} className="bg-surface px-4 py-3.5">
      <div className="font-mono text-[10.5px] tracking-[.09em] text-muted">{label}</div>
      <div
        className={
          "my-[7px] mb-[5px] text-[23px] font-semibold tracking-[-.02em] tabular-nums " +
          (tone === "gain" ? "text-gain" : tone === "loss" ? "text-loss" : "")
        }
      >
        {value}
      </div>
      <div
        data-hint
        data-testid={hintTestId}
        className={
          "text-[11.5px] " + (warn ? "font-medium text-warn-fg" : "text-muted")
        }
      >
        {hint}
      </div>
      <div data-basis className="mt-1 text-[11px] text-muted2">
        {basis}
      </div>
    </div>
  );
}

/** The day's move, measured against the previous trading day's close.
 *
 * A fourth basis, and so a fourth group rather than a card among the three
 * measured from cost. With no comparable prior day the value is an em dash,
 * never $0.00 — zero is a claim that the market was flat, which is not what
 * "there is no yesterday in the table" means.
 */
function DayGroup({
  summary,
  today,
}: {
  summary: PortfolioSummary;
  today: string;
}) {
  if (summary.day_change === null) {
    return (
      <Card
        id="day"
        label="当日盈亏"
      basis={
        <DayStamp
          dayAsOf={summary.day_as_of}
          dayPrevAsOf={summary.day_prev_as_of}
          today={today}
        />
      }
        value={NO_VALUE}
        hint="没有可比的前一个交易日"
        hintTestId="day-hint"
      />
    );
  }

  const parts = [
    summary.day_change_pct === null ? null : pct(summary.day_change_pct),
    `${summary.positions_up} 涨 / ${summary.positions_down} 跌`,
  ].filter((p): p is string => p !== null);

  return (
    <Card
      id="day"
      label="当日盈亏"
      basis={
        <DayStamp
          dayAsOf={summary.day_as_of}
          dayPrevAsOf={summary.day_prev_as_of}
          today={today}
        />
      }
      value={signed(summary.day_change)}
      tone={summary.day_change >= 0 ? "gain" : "loss"}
      hint={parts.join(" · ")}
      hintTestId="day-hint"
    />
  );
}

/** The standing disclosure under the taxable figure.
 *
 * Two counts, each optional, and the whole line disappears once both reach
 * zero — which is what next year looks like once acquisition costs are
 * imported. A warning that stays put after it has nothing left to say
 * teaches the reader to skip it.
 */
function disclosure(annual: AnnualPerformance): { text: string; warn: boolean } {
  const parts: string[] = [];
  if (annual.taxable_non_acquisition_basis > 0) {
    parts.push(`${annual.taxable_non_acquisition_basis} 笔基于年初标记价`);
  }
  if (annual.taxable_sales_without_basis > 0) {
    parts.push(`${annual.taxable_sales_without_basis} 笔无取得成本记录，未计入`);
  }
  if (parts.length === 0) {
    return {
      text: `${annual.taxable_sales_counted} 笔，全部基于取得成本`,
      warn: false,
    };
  }
  return { text: parts.join(" · "), warn: true };
}

export function SummaryCards({
  summary,
  positionCount,
  annual,
  today,
}: {
  summary: PortfolioSummary;
  positionCount: number;
  /** An Error when /annual refused — see the note on the annual group. */
  annual: AnnualPerformance | Error | null;
  /** Passed in rather than read from the clock here: the stamp's staleness
   * must be reproducible in a test, and a component that reads the clock
   * cannot be. */
  today: string;
}) {
  const gap = summary.positions_missing_price;
  const understated = gap > 0 ? `${gap} 个缺报价，总额被低估` : null;
  const pnlTone = summary.total_unrealized_pnl >= 0 ? "gain" : "loss";
  const pnlPct =
    summary.total_cost_basis === 0
      ? ""
      : `${pct((summary.total_unrealized_pnl / summary.total_cost_basis) * 100)} 对成本`;

  const grid =
    "grid gap-px overflow-hidden rounded-[10px] border border-hair bg-hair max-md:grid-cols-1";
  const alert = annualAlert(annual, summary);

  return (
    <>
      {/* One row, six cards. The four group headings are gone; each card
          states its own basis instead. Two columns at 390 would have made
          six rows of a very tall block, so it folds to three across --
          measured, not assumed. */}
      <div
        data-group="cards"
        className={`${grid} mb-[22px] grid-cols-6 max-md:!grid-cols-3`}
      >
        <DayGroup summary={summary} today={today} />
        <Card
          id="market"
          label="市值"
          value={money(summary.total_market_value)}
          basis={`${positionCount} 个持仓`}
          hint={understated}
          warn={understated !== null}
        />
        <Card
          id="cost"
          label="成本"
          value={money(summary.total_cost_basis)}
          basis="含所有历史买入"
        />
        <Card
          id="unrealized"
          label="未实现盈亏"
          value={signed(summary.total_unrealized_pnl)}
          basis={pnlPct}
          hint={understated}
          warn={understated !== null}
          tone={pnlTone}
        />
        <AnnualGroup annual={annual} />
        <TaxableCard annual={annual} />
      </div>
      {alert ? (
        <div
          data-alert
          className="mb-[22px] -mt-[14px] rounded-[7px] border border-warn-bd bg-warn-bg px-3 py-2 text-[11.5px] font-medium leading-[1.6] text-warn-fg"
        >
          {alert}
        </div>
      ) : null}
    </>
  );
}

/** What the residual line says, in the direction it is actually true in.
 *
 * Both directions get a sentence. A word like "outran" is true on half its
 * domain and reads perfectly plausibly on the other half -- this repository
 * has printed `OVERSTATED BY -35,418.82` for exactly that reason.
 *
 * Amounts, never a ratio: the annual group states no percentage, because
 * with no cash account every computable denominator is wrong in a way that
 * reads as right. Saying WHAT WAS CROSSED is clearer anyway.
 *
 * The named cause is the one that is always true. The two sides disagree
 * about fees by construction -- a purchase enters the cost pool at
 * qty * price while a sale's proceeds come out net of them -- and surfacing
 * that is what this check is for.
 */
function residualLine(
  residual: number,
  threshold: number,
  direction: "value_ahead" | "ledger_ahead",
): string {
  const which =
    direction === "value_ahead"
      ? "市值的变化比账本记的盈亏多"
      : "账本记的盈亏比市值的变化多";
  return (
    `残差 ${signed(residual)}，超过 ${money(threshold)} 的阈值：${which}。` +
    "可能来自两侧对手续费的不同口径。"
  );
}

/** The residual warning, or null.
 *
 * Computed here rather than inside the card, because it is rendered BELOW
 * the row. A six-card grid is equal-height, so a sentence inside one
 * 166px cell stretches all six: measured at 1280 the row went 180 -> 337
 * with the warning present, five of those cards mostly blank, and at 375
 * the box came out 81px wide and 190px tall with the row at 691. Shortening
 * the wording was not the lever -- the narrowest phrasing still landed at
 * 301. A strip under the row keeps every reason the requirement gave (no
 * seventh card, not a whole-card replacement, warn-coloured, the P&L figure
 * still on screen) and names the card it is about instead of sitting in it.
 */
function annualAlert(
  annual: AnnualPerformance | Error | null,
  summary: PortfolioSummary,
): string | null {
  if (annual instanceof Error || annual === null) return null;

  const check = reconcile({
    reconcile_start: annual.reconcile_start,
    reconcile_flow: annual.reconcile_flow,
    reconcile_ledger: annual.reconcile_ledger,
    reconcile_excluded: annual.reconcile_excluded,
    end_value: summary.total_market_value,
    positions_missing_price: summary.positions_missing_price,
  });

  if (check.kind === "residual") {
    return (
      "「今年」" +
      residualLine(check.residual, check.threshold, check.direction)
    );
  }
  if (check.kind === "sets_disagree") {
    return (
      `「今年」两侧对「哪些持仓有报价」的判定不一致（对账排除 ${check.reconcileExcluded} 个，` +
      `概览排除 ${check.positionsMissingPrice} 个）。` +
      "在这一项对齐之前，下面的残差说明不了算法是否一致。"
    );
  }
  return null;
}

function AnnualGroup({ annual }: { annual: AnnualPerformance | Error | null }) {
  if (annual instanceof Error || annual === null) {
    // /annual can refuse — a lot that held shares at the start of the year
    // with no baseline gets a 409 rather than an answer. Rendering 0 here
    // would state that the year was flat, which is a claim; nothing is
    // known. The other three cards are unaffected, which is why this is a
    // separate endpoint at all.
    return (
      <div
        data-card="annual"
        data-testid="annual-unavailable"
        className="bg-surface px-4 py-3.5"
      >
        <div className="font-mono text-[10.5px] tracking-[.09em] text-muted">
          今年
        </div>
        <div className="my-[7px] mb-[5px] text-[15px] font-medium text-warn-fg">
          年度基准不完整，暂时算不出
        </div>
        <div className="text-[11.5px] text-muted">
          某个年初就持有的仓位缺少年初基准。上面三张卡不受影响。
        </div>
        {/* The basis stays even with no figure under it. It is what this
            card WOULD have measured, and it is the only thing separating
            this card from the one beside it while both are unavailable. */}
        <div data-basis className="mt-1 text-[11px] text-muted2">
          <b className="font-semibold">对年初市价</b>
        </div>
      </div>
    );
  }

  // The two parts BEFORE their sum, and joined by a comma rather than by a
  // subset word. They do add up, so it is a real partition -- but they carry
  // opposite signs, and "net −N, of which vested +M" is arithmetic that is
  // true and language that is not.
  //
  // Guarded with the SAME rule reconcile() uses, from the same function.
  // Vercel and Render deploy off one push and finish in whatever order they
  // finish; in the window where the frontend is ahead these KEYS are absent,
  // and signed(undefined) is "−$NaN" printed onto the card. The declared type
  // says `number`, so tsc says nothing. reconcile() was guarded and this line
  // was not -- one rule, two implementations, a guard on one of them.
  const hasFlows =
    present(annual.flow_cash) &&
    present(annual.flow_vested) &&
    present(annual.flow_net);
  const flows = hasFlows
    ? `现金 ${signed(annual.flow_cash)}，归属股 ${signed(annual.flow_vested)}` +
      ` → 净 ${signed(annual.flow_net)}`
    : null;

  return (
    <Card
      id="annual"
      label="今年"
      basis={
        <>
          <b className="font-semibold">对年初市价</b>
          {` · 年初总市值 ${money(annual.starting_value)} · 含已实现与未实现`}
        </>
      }
      value={signed(annual.total)}
      tone={annual.total >= 0 ? "gain" : "loss"}
      hint={
        <>
          {flows}
          {present(annual.reconcile_excluded) && annual.reconcile_excluded > 0 ? (
            <>
              <br />
              {`${annual.reconcile_excluded} 个持仓缺报价，未计入上面的对账`}
            </>
          ) : null}
        </>
      }
    />
  );
}

/** Realised for tax, measured from what the shares cost.
 *
 * Its own group rather than a third annual card. It answers a different
 * question from the two beside it — those measure from the year-start mark
 * — and the two answers were the same number on every position until the
 * broker's figures landed on EBAY, where they now differ by about $17k.
 * Sitting in one group survived only on that coincidence.
 *
 * The app supplies inputs, never a tax figure: this is realised proceeds
 * less recorded cost, with no view on holding period, wash sales, annual
 * deduction limits or any other income.
 */
function TaxableCard({ annual }: { annual: AnnualPerformance | Error | null }) {
  if (annual instanceof Error || annual === null) {
    return (
      <div data-card="taxable" className="bg-surface px-4 py-3.5">
        <div className="font-mono text-[10.5px] tracking-[.09em] text-muted">
          应税已实现
        </div>
        <div className="my-[7px] mb-[5px] text-[15px] font-medium text-warn-fg">
          暂时算不出
        </div>
        <div className="text-[11.5px] text-muted">与上面同一个原因。</div>
        <div data-basis className="mt-1 text-[11px] text-muted2">
          <b className="font-semibold">对取得成本 · 仅应税</b>
        </div>
      </div>
    );
  }

  if (annual.taxable_sales_counted === 0 && annual.taxable_sales_without_basis === 0) {
    // No taxable sales at all. $0.00 would state that the year netted to
    // nothing; there is simply nothing to net.
    return (
      <Card
        id="taxable"
        label="应税已实现"
        basis={<b className="font-semibold">对取得成本 · 仅应税</b>}
        value={NO_VALUE}
        hint="今年应税账户没有卖出"
        hintTestId="taxable-disclosure"
      />
    );
  }

  const line = disclosure(annual);
  return (
    <Card
      id="taxable"
      label="应税已实现"
      basis={<b className="font-semibold">对取得成本 · 仅应税</b>}
      value={signed(annual.taxable_realized)}
      tone={annual.taxable_realized >= 0 ? "gain" : "loss"}
      hint={line.text}
      warn={line.warn}
      hintTestId="taxable-disclosure"
    />
  );
}

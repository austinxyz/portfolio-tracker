/**
 * What one point on the curve says when it is picked.
 *
 * Six figures, each in its own cell: the day, the cumulative return, the
 * segment return, the amount, and one per benchmark. Cells rather than a
 * paragraph because assertions on a block of prose can be satisfied by a
 * NEIGHBOUR -- the composition table once shipped `0.0%` in a share cell
 * under a test that found its dash in the market-value cell beside it.
 *
 * The AMOUNT and the SEGMENT RETURN are not the same population. The
 * return divides by the comparable basket -- what was priced at both ends
 * of the segment -- and the amount is everything priced that day. They
 * agree on almost every day, so `outside_segment` is the only place the
 * difference is visible, and the reader cannot derive it from the six
 * figures shown.
 */

import type { TrendPoint } from "@/lib/api";
import { NO_VALUE, money, pct } from "../format";

/** True only for a value the backend actually sent.
 *
 * NOT `!== null`. The two services deploy independently, so on every
 * release the front end runs against the previous backend for a while and
 * these keys are simply absent -- and `undefined !== null` is true, which
 * is how a page here once rendered "比 undefined". `tsc` says nothing:
 * the type claims the key is there.
 */
function present(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function Cell({
  name,
  label,
  value,
  tone,
}: {
  name: string;
  label: string;
  value: string;
  tone?: "gain" | "loss";
}) {
  return (
    <div data-cell={name} className="flex flex-col gap-[3px]">
      <span className="font-mono text-[10.5px] tracking-[.09em] text-muted2">{label}</span>
      <span
        className={
          "font-mono text-[16px] font-semibold tabular-nums " +
          (tone === "gain" ? "text-gain" : tone === "loss" ? "text-loss" : "text-muted")
        }
      >
        {value}
      </span>
    </div>
  );
}

const toneOf = (n: number) => (n >= 0 ? "gain" : "loss");

export function TrendReadout({
  point,
  benchmarks,
}: {
  point: TrendPoint;
  /** In the server's stated order, so the readout lists them the way the
   *  legend and the lines do. */
  benchmarks: string[];
}) {
  const segment = present(point.segment) ? point.segment : null;
  const outside = present(point.outside_segment) ? point.outside_segment : null;

  return (
    <div
      data-readout
      className="border-t border-hair bg-surface2 px-[18px] py-3 text-[11.5px] leading-[1.6] text-muted"
    >
      <div className="flex flex-wrap items-end gap-6 max-md:gap-3.5">
        <Cell name="day" label="日期" value={point.day} />
        <Cell
          name="cumulative"
          label="累计"
          value={present(point.portfolio) ? pct(point.portfolio) : NO_VALUE}
          tone={present(point.portfolio) ? toneOf(point.portfolio) : undefined}
        />
        {/* A dash, never `0.0%`. Zero asserts the portfolio did not move;
            the truth here is that this stretch could not be measured, and
            the two are different statements sharing one slot. */}
        <Cell
          name="segment"
          label="当段"
          value={segment === null ? NO_VALUE : pct(segment)}
          tone={segment === null ? undefined : toneOf(segment)}
        />
        <Cell
          name="amount"
          label="当日金额"
          value={present(point.value) ? money(point.value) : NO_VALUE}
        />
        {benchmarks.map((name) => (
          <Cell
            key={name}
            name={`bench:${name}`}
            label={`${name} 累计`}
            value={
              present(point.benchmarks?.[name]) ? pct(point.benchmarks[name]) : NO_VALUE
            }
          />
        ))}
      </div>

      {segment === null && (
        <p className="mt-2.5">
          当段<b className="font-semibold text-ink">算不出来</b>
          ：这一天没有可以与之相比的前一个已画点 —— 不是「没动」。累计仍然有数，它是链式复合的结果，跳过了算不出来的那一段。
        </p>
      )}

      {/* Scoped to the selected day IN WORDS. The page also carries a
          whole-range version of this disclosure; both appear at once and
          give different numbers, so a sentence that does not say what it
          covers reads as though one of the two were miscounted. */}
      {outside !== null && outside > 0 && (
        <p data-outside className="mt-2.5">
          <b className="font-semibold text-ink">这一天</b>有{" "}
          <b className="font-semibold text-ink">{outside} 个持仓</b>
          计入了当日金额，但<b className="font-semibold text-ink">未计入当段收益率</b>{" "}
          —— 它们在紧邻的前一个已画点上没有报价。
        </p>
      )}
    </div>
  );
}

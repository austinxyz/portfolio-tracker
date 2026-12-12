import type { CompositionOut } from "@/lib/api";
import { NO_VALUE, money } from "../format";
import { CompositionStack, type Axis } from "./CompositionStack";
import { dayTotal } from "./day";

/**
 * The composition card: chart, legend, and the three things the reader has
 * to be told for the chart to mean what it looks like.
 *
 * Each disclosure has a condition, and each condition has a test on BOTH
 * sides. An unconditional sentence passes every test that only checks it
 * appears, and this repository has shipped one that was false on the run
 * it was printed for.
 */

/** Why the two pages disagree, in one sentence that names both.
 *
 * Saying only what THIS page does is not a comparison, and comparison is
 * the entire reason the sentence exists: the reader will hold the two
 * charts side by side and find they do not reconcile. */
const CARRY_NOTE = (
  <>
    某一笔持仓缺当日报价时，这一页<b className="font-semibold text-ink">沿用它上一个已知价</b>，
    而<b className="font-semibold text-ink">趋势页是整天排除</b> ——
    那边算的是收益率，一个结转价会凭空造出一天 0 收益；这边算的是构成，
    结转给出的比例与前一天相同，那是事实。
  </>
);

/** What a group reads in the legend on the LAST day.
 *
 * A dash when the group has no value that day -- it was drawn earlier in
 * the window but has since stopped being priceable. `$0.00` is a number
 * the owner could act on; "we cannot price this any more" is not, and the
 * two must not look alike. Found in the browser, not by a test: the
 * seeded account holding a ticker that stops being quoted read "$0.00".
 */
function legendFigure(
  value: number | undefined,
  total: number,
  axis: Axis,
): string {
  if (value === undefined) return NO_VALUE;
  if (axis === "abs") return money(value);
  return total > 0 ? `${((value / total) * 100).toFixed(1)}%` : NO_VALUE;
}

export function CompositionView({
  data,
  dim,
  axis,
  markIndex,
  colorOf,
  labelOf,
}: {
  data: CompositionOut;
  dim: "bucket" | "account";
  axis: Axis;
  /** Which point the ring below is showing, marked on the chart so the
   *  two read as one picture rather than two. */
  markIndex: number | null;
  colorOf: (group: string) => string;
  labelOf: (group: string) => string;
}) {
  const { points, groups, never_priced, never_priced_cost } = data;
  const last = points.length ? points[points.length - 1].groups : {};
  const total = dayTotal(last);

  if (points.length === 0) {
    return (
      <div className="rounded-[10px] border border-hair bg-surface">
        <div
          data-never-priced
          className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg"
        >
          这个区间里<b className="font-semibold">没有可画的报价</b> ——
          <b className="font-semibold">
            {" "}
            {never_priced} 个持仓
          </b>
          一次都没有报价（成本合计 <b className="font-semibold">{money(never_priced_cost)}</b>）。
          <b className="font-semibold">先把价格抓回来</b>。
          这里画不出图，不代表这些仓位没有变动。
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-[10px] border border-hair bg-surface">
      <CompositionStack data={data} axis={axis} markIndex={markIndex} colorOf={colorOf} />

      <div className="flex flex-wrap gap-x-[18px] gap-y-1.5 px-[18px] pt-3.5 pb-1">
        {groups.map((group) => (
          <span
            key={group}
            data-legend={group}
            className="inline-flex items-center gap-1.5 font-mono text-[11.5px] text-muted"
          >
            <span
              className="h-[9px] w-[9px] shrink-0 rounded-[2px]"
              style={{ background: colorOf(group) }}
            />
            {labelOf(group)} {legendFigure(last[group], total, axis)}
          </span>
        ))}
      </div>

      <div className="mt-3 border-t border-hair px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-muted">
        层的顺序与颜色按<b className="font-semibold text-ink">最后一天的已定价市值</b>排，
        整段区间内固定 —— 逐日重排的堆叠图读不了。
        <br />
        {CARRY_NOTE}
        {dim === "bucket" && (
          <>
            <br />
            桶是<b className="font-semibold text-ink">按当前分类回溯适用</b>的：
            重分类一个 ticker 会重写这张图的整段历史。
            分母是<b className="font-semibold text-ink">全部已定价持仓</b>（含未分类），
            而桶页那个环用的是<b className="font-semibold text-ink">七桶分母</b>。
          </>
        )}
      </div>

      {never_priced > 0 && (
        <div
          data-never-priced
          className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg"
        >
          <b className="font-semibold">{never_priced} 个持仓</b>在这个区间里一次都没有报价
          （成本合计 <b className="font-semibold">{money(never_priced_cost)}</b>），
          它们不在任何一层里。这张图少了这一块。
        </div>
      )}
    </div>
  );
}

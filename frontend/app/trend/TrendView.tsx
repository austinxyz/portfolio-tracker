import Link from "next/link";

import type { Trend } from "@/lib/api";
import { money, pct } from "../format";
import { TrendLine, benchmarkStyle } from "./TrendLine";
import { trendHref, selectedPoint, type TrendQuery } from "./query";
import { TrendReadout } from "./TrendReadout";
import { parseSlice, sliceParam, type Slice } from "./slice";

/**
 * Portfolio against benchmark, time-weighted.
 *
 * The chart is the smaller half of this page. Three disclosures under it
 * carry things the curve cannot show on its own, and each is written to be
 * useful rather than merely present:
 *
 *   - Holdings dropped for want of a price. Excluding them and counting
 *     them as zero draw an IDENTICAL curve, so this count is the only
 *     place the difference is observable.
 *   - The dividend gap, WITH ITS DIRECTION. The holdings yield more than
 *     the benchmark does, so the excess shown is too low. "Excludes
 *     dividends" on its own leaves the reader unable to work out the sign,
 *     which is the only part that changes what they would do.
 *   - A bucket's retroactivity, which is true of bucket slices and false
 *     of account ones.
 *
 * Each renders only when it applies. A disclosure that is always on reads
 * as a standing instruction and stops being read.
 */

function Figure({
  label,
  value,
  tone,
  small,
}: {
  label: string;
  value: string;
  tone?: "gain" | "loss";
  small?: boolean;
}) {
  return (
    <div className="flex flex-col gap-[3px]">
      <span className="font-mono text-[10.5px] tracking-[.09em] text-muted2">{label}</span>
      <span
        className={
          "font-mono font-semibold tabular-nums " +
          (small ? "text-[18px] " : "text-[21px] ") +
          (tone === "gain" ? "text-gain" : tone === "loss" ? "text-loss" : "text-muted")
        }
      >
        {value}
      </span>
    </div>
  );
}

function toneOf(n: number): "gain" | "loss" {
  return n >= 0 ? "gain" : "loss";
}

/** Percentage points, not percent.
 *
 * The excess is a difference of two percentages, and writing it with a `%`
 * invites reading it as a relative one. */
function points(n: number): string {
  return `${pct(n).replace("%", "")} pp`;
}

function Chip({
  label,
  slice,
  selected,
  query,
}: {
  label: string;
  slice: Slice;
  selected: boolean;
  /** The rest of the URL, carried through. A chip that rebuilt the query
   *  string from its own field would drop the selected day -- which is
   *  precisely how the trades page lost its bucket filter. */
  query: TrendQuery;
}) {
  return (
    <Link
      href={trendHref(query, { slice: sliceParam(slice) ?? "all" })}
      aria-current={selected ? "true" : undefined}
      className={
        "rounded-full border px-2.5 py-[3px] text-[12px] whitespace-nowrap " +
        (selected
          ? "border-ink font-semibold text-ink"
          : "border-hair bg-surface text-muted")
      }
    >
      {label}
    </Link>
  );
}

export function TrendView({
  trend,
  query,
  accounts,
  buckets,
}: {
  trend: Trend;
  /** Both switches as the URL holds them, parsed here so the page, the
   *  chips and the chart cannot disagree about what is selected. */
  query: TrendQuery;
  accounts: string[];
  buckets: { slug: string; label: string }[];
}) {
  const selected = parseSlice(query.slice);
  // Nothing selected by default. The composition page starts on the
  // window's first point because it draws two rings side by side; this
  // page draws one line and has nothing to say until a point is picked.
  const picked = selectedPoint(
    trend.points.map((p) => p.day),
    query.day,
  );
  const isSelected = (candidate: Slice) =>
    candidate.kind === selected.kind &&
    (candidate.kind === "all" ||
      ("value" in candidate && "value" in selected && candidate.value === selected.value));

  return (
    <div className="rounded-[10px] border border-hair bg-surface">
      <div className="flex flex-wrap items-end gap-6 border-b border-hair px-[18px] py-4 max-md:gap-3.5">
        <Figure
          label="组合"
          value={pct(trend.portfolio_return)}
          tone={toneOf(trend.portfolio_return)}
        />
        {trend.benchmarks.map((name) => (
          <Figure
            key={name}
            label={name}
            value={pct(trend.benchmark_returns[name] ?? 0)}
            small
          />
        ))}
        {/* Never a bare 「超额」. Two of these sit side by side and can
            carry opposite signs, so an unlabelled one has no meaning --
            the same failure this repository has paid for before, where one
            word carried two definitions. */}
        {trend.benchmarks.map((name) => (
          <Figure
            key={`x:${name}`}
            label={`超额 vs ${name}`}
            value={points(trend.excess_pp[name] ?? 0)}
            tone={toneOf(trend.excess_pp[name] ?? 0)}
          />
        ))}
        {/* The two dates, always. A percentage with no period attached
            leaves the reader unable to tell what it measured. */}
        <div className="ml-auto text-right text-[11.5px] leading-[1.45] text-muted max-md:ml-0 max-md:w-full max-md:text-left">
          区间 <b className="font-mono text-ink">{trend.start ?? "—"}</b> →{" "}
          <b className="font-mono text-ink">{trend.end ?? "—"}</b>
          <br />共 <b className="font-mono text-ink">{trend.points.length}</b> 个交易日
        </div>
      </div>

      <div className="flex flex-nowrap items-center gap-1.5 overflow-x-auto border-b border-hair bg-surface2 px-[18px] py-2.5">
        <span className="mr-0.5 font-mono text-[10.5px] tracking-[.09em] text-muted2">
          切片
        </span>
        <Chip
          label="全部"
          slice={{ kind: "all" }}
          selected={isSelected({ kind: "all" })}
          query={query}
        />
        {accounts.map((name) => (
          <Chip
            key={name}
            label={name}
            slice={{ kind: "account", value: name }}
            selected={isSelected({ kind: "account", value: name })}
            query={query}
          />
        ))}
        {buckets.map((bucket) => (
          <Chip
            key={bucket.slug}
            label={bucket.label}
            slice={{ kind: "bucket", value: bucket.slug }}
            selected={isSelected({ kind: "bucket", value: bucket.slug })}
            query={query}
          />
        ))}
      </div>

      <div className="px-[18px] pb-1.5 pt-3.5">
        <TrendLine
          points={trend.points}
          width={700}
          height={230}
          className="h-[230px] w-full max-md:h-[170px]"
          hrefFor={(index) => trendHref(query, { day: trend.points[index].day })}
          selectedIndex={picked?.index ?? null}
        />
      </div>

      {picked && (
        <>
          {/* The snap, when there was one. Saying nothing would leave the
              reader looking at a date they did not ask for with no sign
              that anything was substituted. */}
          {picked.asked && (
            <div className="px-[18px] pb-1 text-[11.5px] text-muted2">
              <b className="font-mono text-ink">{picked.asked}</b>{" "}
              不是一个已画出的交易日，显示的是不晚于它的最后一个点。
            </div>
          )}
          <TrendReadout
            point={trend.points[picked.index]}
            benchmarks={trend.benchmarks}
          />
        </>
      )}

      <div className="flex gap-4 px-[18px] pb-3 text-[12px] text-muted">
        <span className="flex items-center gap-1.5">
          <i className="inline-block h-0 w-3.5 border-t-[2.5px] border-cat1" />
          组合（时间加权）
        </span>
        {/* Swatches drawn from the same table the lines read, so a change
            of dash pattern cannot leave the legend describing the previous
            one. Inline styles because the pattern is data, not a class. */}
        {trend.benchmarks.map((name) => (
          <span key={name} data-legend-benchmark className="flex items-center gap-1.5">
            <i
              className="inline-block h-0 w-3.5"
              style={{
                borderTopWidth: 2,
                borderTopStyle: benchmarkStyle(name).border,
                borderTopColor: benchmarkStyle(name).stroke,
              }}
            />
            {name}
          </span>
        ))}
      </div>

      <div className="border-t border-hair px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-muted">
        收益率为<b className="font-semibold text-ink">时间加权</b>：买入与卖出按当日流水剔除，所以加仓不会被算成上涨。
        {/* The axis carries month labels now, which makes it look like a
            time axis. It is not: points sit one trading day apart however
            many calendar days separate them, so a gap occupies no extra
            width and a break is shown by the LINE breaking. */}{" "}
        横轴按<b className="font-semibold text-ink">交易日</b>等距，<b className="font-semibold text-ink">距离不代表时长</b>：被跳过的那几天占的宽度与相邻两天一样。
        {trend.excluded_positions > 0 && (
          <>
            {" "}
            {/* States its SCOPE. The readout carries a per-point version
                of this same disclosure, both appear at once, and they give
                different numbers -- a sentence that does not say what it
                covers reads as though one of the two were miscounted. */}
            {/* `data-excluded-note` so the tests can read THIS sentence
                rather than the page. Two of them assert what the wording
                must not say, and a page-wide search lets any other
                sentence satisfy or defeat them.

                仓位 not 持仓: the latter says "currently held", and a
                position cleared inside the window is not. Since the curve
                started covering positions held DURING the window, most of
                the excluded ones are closed.

                The basis travels with the amount. 规模 on its own is a
                claim the reader cannot place: on production data the
                candidate bases (year-start value plus in-window buys,
                sale proceeds, the larger of the two) sit within about 6%
                of each other, so no figure identifies itself. */}
            <span data-excluded-note>
              <b className="font-semibold text-ink">
                整个区间内有 {trend.excluded_positions} 个仓位全程没有报价被排除
              </b>
              （<b className="font-semibold text-ink">
                规模约 {money(trend.excluded_value)}：期初市值 + 期内买入
              </b>），它们不进分子也不进分母。
            </span>
          </>
        )}
        {trend.skipped_days > 0 && (
          <>
            {" "}
            <b className="font-semibold text-ink">{trend.skipped_days} 个交易日</b>没有画出：那几天三条线都断，也不参与累计。
            {/* Attribution, and only for benchmarks that actually cost
                days. A line reading "SPY 缺价 0 天" is true and useless,
                and a sentence that renders in only half its value range is
                a shape this repository has already paid for.

                NEVER 「其中」 or any other subset word. These are separate
                measures, not a breakdown: a day missing both benchmarks is
                charged to EACH, so they can total more than the figure
                just stated -- 1 day skipped with SPY 1 and QQQ 1 is
                ordinary, and "of which" makes the page contradict itself.
                Each benchmark gets its own standalone sentence. */}
            {Object.entries(trend.missing_benchmark_days)
              .filter(([, days]) => days > 0)
              .map(([name, days]) => (
                <span key={name}>
                  {" "}
                  <b className="font-semibold text-ink">{name}</b> 有{" "}
                  <b className="font-semibold text-ink">{days}</b>
                  {" 天缺价，这些天无法与它比较。"}
                </span>
              ))}
          </>
        )}
      </div>

      {/* Named, not counted. One benchmark's data problem is actionable
          only if the reader knows which one to go and backfill. The chart
          is still drawn: losing a comparison line must not cost the reader
          their own curve. */}
      {trend.unavailable_benchmarks.length > 0 && (
        <div className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg">
          这个区间里 <b className="font-semibold">{trend.unavailable_benchmarks.join(" 与 ")}</b> 没有报价，已从对比中移除 —— 上面没有对{trend.unavailable_benchmarks.length > 1 ? "它们" : "它"}的比较。这不是「基准没有变动」。
        </div>
      )}

      {selected.kind === "bucket" && (
        <div className="border-t border-hair px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-muted">
          桶按<b className="font-semibold text-ink">当前分类</b>回溯适用 —— 改变某个 ticker 的桶，会改变这条曲线的<b className="font-semibold text-ink">历史</b>。账户切片不受此影响。
        </div>
      )}

      {/* Last, and in the warn palette, because it is the one caveat with a
          SIGN: the holdings yield more than the benchmark, so the excess
          above is understated. Saying only "excludes dividends" would
          leave the reader unable to work out which way. */}
      <div className="border-t border-warnBd bg-warnBg px-[18px] py-2.5 text-[11.5px] leading-[1.6] text-warnFg">
        曲线为<b className="font-semibold">价格收益，不含股息</b> —— 持仓里 JEPI / SCHD 的派息高于
        {trend.benchmarks.length > 0 ? ` ${trend.benchmarks.join(" 与 ")}` : "基准"}，所以
        <b className="font-semibold">实际表现优于此处所示</b>，上面
        {trend.benchmarks.length > 1 ? "两个对比数字" : "对比数字"}都是被低估的。
      </div>
    </div>
  );
}

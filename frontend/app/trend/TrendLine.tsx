/**
 * The portfolio's cumulative-return curve and one per benchmark, and
 * nothing else.
 *
 * Same division of labour as `Ring`: this component is handed points that
 * already carry their percentages and knows nothing about time-weighting,
 * baskets or denominators. Those live on the server, in one place, which
 * is why the figures printed above the chart and the shape of the chart
 * cannot disagree.
 *
 * Server-rendered SVG, no chart library and no client boundary -- the same
 * reasoning as the rings: a dependency and a second client boundary bought
 * for a hover tooltip.
 */

import { monthTicks } from "./monthTicks";

/** How each benchmark is drawn.
 *
 * ONE table, read by both the line and the legend. Two lists would drift:
 * changing a dash pattern here and forgetting the swatch there produces a
 * legend that confidently mislabels the chart, and no test reaches that.
 *
 * Neutral shades throughout. A categorical colour means "a holding"
 * everywhere else in this console -- the rings, the table dots -- so
 * giving one to a benchmark says the reader owns it.
 */
export const BENCHMARK_STYLE: Record<
  string,
  { stroke: string; dash: string; border: "dashed" | "dotted" }
> = {
  SPY: { stroke: "var(--color-muted2)", dash: "5 4", border: "dashed" },
  QQQ: { stroke: "var(--color-muted)", dash: "1 3", border: "dotted" },
};

// `border` is carried here rather than derived from `dash` at the call
// site: the legend is CSS and the line is SVG, and deriving one from the
// other puts a second, silent mapping between them.
const FALLBACK_STYLE = {
  stroke: "var(--color-muted2)",
  dash: "3 3",
  border: "dashed",
} as const;

export function benchmarkStyle(name: string) {
  return BENCHMARK_STYLE[name] ?? FALLBACK_STYLE;
}

export interface TrendPoint {
  day: string;
  /** Cumulative portfolio return to this day, in percent. */
  portfolio: number;
  /** Cumulative return per benchmark to this day, in percent. */
  benchmarks: Record<string, number>;
  /** Comparable days were dropped immediately before this one.
   *
   * Stated by the server rather than inferred here: trading days are not
   * contiguous calendar days, so a three-day step between points is a
   * weekend as often as it is a dropped day. */
  break_before: boolean;
  /** That day's priced market value, following the slice. NOT the same
   *  population as `portfolio` -- see `TrendReadout`. */
  value: number;
  /** The move since the previous drawn point, or null when there was none
   *  to measure. */
  segment: number | null;
  /** Holdings priced that day but outside the segment's basket, or null
   *  when there is no segment for them to be outside of. */
  outside_segment: number | null;
}

const PAD = { left: 44, right: 12, top: 14, bottom: 26 };

/** Consecutive points with no break between them.
 *
 * A run is drawn as one polyline and runs are never joined. Drawing
 * through a gap would assert the portfolio moved smoothly across days
 * nobody could price -- the exact claim that skipping those days instead
 * of flattening them exists to avoid.
 */
function runs(points: TrendPoint[]): TrendPoint[][] {
  const out: TrendPoint[][] = [];
  for (const point of points) {
    if (!out.length || point.break_before) out.push([point]);
    else out[out.length - 1].push(point);
  }
  return out;
}

export function TrendLine({
  points,
  width,
  height,
  className,
  hrefFor,
  selectedIndex = null,
}: {
  points: TrendPoint[];
  width: number;
  height: number;
  className?: string;
  /** Where clicking point `index` goes. Built by the page's one URL
   *  builder and passed in, so this component never assembles a URL and
   *  therefore cannot assemble half of one. */
  hrefFor?: (index: number) => string;
  selectedIndex?: number | null;
}) {
  // Union of the keys, in first-seen order. Taking the first point's keys
  // would drop a benchmark that only becomes available later; sorting
  // would make the legend order depend on the alphabet rather than on the
  // server's stated order.
  const names: string[] = [];
  for (const point of points) {
    for (const name of Object.keys(point.benchmarks)) {
      if (!names.includes(name)) names.push(name);
    }
  }

  const values = points.flatMap((p) => [p.portfolio, ...Object.values(p.benchmarks)]);
  // Zero is always on the chart: both curves start there, and a y-axis
  // that floated would make a flat series look eventful.
  const top = Math.max(0, ...values);
  const bottom = Math.min(0, ...values);
  const span = top - bottom || 1;

  const x = (index: number) =>
    points.length < 2
      ? PAD.left
      : PAD.left + ((width - PAD.left - PAD.right) * index) / (points.length - 1);
  const y = (value: number) =>
    PAD.top + ((height - PAD.top - PAD.bottom) * (top - value)) / span;

  // One spacing wide, at least a pixel so a single-point series still has
  // something to land on.
  const plot = width - PAD.left - PAD.right;
  const spacing = points.length < 2 ? plot : Math.max(plot / (points.length - 1), 1);
  // SHIFTED to stay inside the plotting area rather than truncated, so the
  // first and last are the same size to a fingertip as the ones between.
  // That is also why their centres are not their points, and why the test
  // asserts COVERAGE rather than centre-equals-x: written as equality it
  // reddens at both ends, and the natural way to "fix" that is to push the
  // hotspots off the chart.
  const hotspot = (index: number) =>
    Math.min(Math.max(x(index) - spacing / 2, PAD.left), width - PAD.right - spacing);

  const selected =
    selectedIndex !== null && selectedIndex >= 0 && selectedIndex < points.length
      ? selectedIndex
      : null;

  /** The x a point is DRAWN at, rounded once, here.
   *
   * The polyline rounds its coordinates and anything comparing itself to
   * the line has to round the same way -- otherwise "the marker is on the
   * line" holds only for point counts that divide evenly, which a small
   * fixture does and 160 trading days do not. Rounding in one place makes
   * them the same number by construction rather than by agreement. */
  const drawnX = (index: number) => Number(x(index).toFixed(1));

  const at = new Map(points.map((p, i) => [p.day, i]));
  const path = (run: TrendPoint[], pick: (p: TrendPoint) => number) =>
    run.map((p) => `${drawnX(at.get(p.day)!)},${y(pick(p)).toFixed(1)}`).join(" ");

  // Where the zero line sits, as a fraction of the drawing area. Used to
  // place the axis label in HTML rather than inside the SVG: the SVG is
  // stretched horizontally (below), and text inside it would stretch too.
  const zeroFraction = (PAD.top + ((height - PAD.top - PAD.bottom) * top) / span) / height;

  return (
    <div className={"relative " + (className ?? "")}>
      <span
        data-zero-label
        className="pointer-events-none absolute left-0 -translate-y-1/2 font-mono text-[10px] text-muted2"
        style={{ top: `${(zeroFraction * 100).toFixed(2)}%` }}
      >
        0%
      </span>
      <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      // The card is fluid and this viewBox is not. Left to scale
      // uniformly the chart is letterboxed inside its own card -- measured
      // at 995px wide, the line spanned 191..835 with empty space either
      // side. Stretching fills it; `non-scaling-stroke` below keeps the
      // strokes an even weight while it does, and the only text on this
      // chart lives outside the SVG for the same reason.
      preserveAspectRatio="none"
      // No `role="img"`: it prunes this whole subtree from the
      // accessibility tree, and the per-point links below live inside the
      // SVG. They would stay clickable with a mouse and disappear for a
      // screen reader -- which an href assertion cannot tell apart,
      // because the href is there either way.
      aria-label="组合与基准的累计收益曲线"
      className="h-full w-full"
    >
      <line
        x1={PAD.left}
        y1={y(0)}
        x2={width - PAD.right}
        y2={y(0)}
        stroke="var(--color-hair)"
        strokeWidth="1"
        vectorEffect="non-scaling-stroke"
      />
      {names.flatMap((name) =>
        runs(points).map((run, index) => (
          <polyline
            key={`b:${name}:${index}`}
            data-line="benchmark"
            data-benchmark={name}
            fill="none"
            stroke={benchmarkStyle(name).stroke}
            strokeWidth="2"
            strokeDasharray={benchmarkStyle(name).dash}
            vectorEffect="non-scaling-stroke"
            points={path(run, (p) => p.benchmarks[name])}
          />
        )),
      )}
      {selected !== null && (
        <line
          data-marker
          x1={drawnX(selected)}
          y1={PAD.top}
          x2={drawnX(selected)}
          y2={height - PAD.bottom}
          stroke="var(--color-muted2)"
          strokeWidth="1"
          vectorEffect="non-scaling-stroke"
        />
      )}
      {runs(points).map((run, index) => (
        <polyline
          key={`p${index}`}
          data-line="portfolio"
          fill="none"
          stroke="var(--color-cat1)"
          strokeWidth="2.5"
          vectorEffect="non-scaling-stroke"
          points={path(run, (p) => p.portfolio)}
        />
      ))}
      {/* Dots after the lines so they sit on top, one per curve: the
          readout lists a figure for each line, and the dots are what say
          which figure belongs to which. */}
      {selected !== null && (
        <>
          <circle
            data-marker-dot="portfolio"
            cx={drawnX(selected)}
            cy={y(points[selected].portfolio)}
            r="3.5"
            fill="var(--color-surface)"
            stroke="var(--color-cat1)"
            strokeWidth="2"
            vectorEffect="non-scaling-stroke"
          />
          {names.map((name) => (
            <circle
              key={`m:${name}`}
              data-marker-dot={name}
              cx={drawnX(selected)}
              cy={y(points[selected].benchmarks[name])}
              r="3"
              fill="var(--color-surface)"
              stroke={benchmarkStyle(name).stroke}
              strokeWidth="1.5"
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </>
      )}
      {/* Hotspots last: they are transparent and have to be what the
          pointer lands on. */}
      {hrefFor &&
        points.map((point, index) => (
          <a key={`h${index}`} href={hrefFor(index)}>
            <rect
              data-hit={index}
              x={hotspot(index)}
              y={PAD.top}
              width={spacing}
              height={height - PAD.top - PAD.bottom}
              fill="transparent"
            >
              <title>{point.day}</title>
            </rect>
          </a>
        ))}
      </svg>
      {/* Ticks in HTML, positioned by the SAME fraction `x()` uses --
          which works because `preserveAspectRatio="none"` makes the SVG's
          horizontal coordinate exactly the container's percentage.

          Not SVG <text>: the stretch would distort it, and `role="img"`
          on the SVG prunes its whole subtree from the accessibility tree,
          so a label in there would be invisible to a screen reader too.
          Only a static assertion catches either. */}
      {monthTicks(points).map((tick) => (
        <span
          // Keyed by index, not by label: labels are month-only, so two
          // Januaries would collide the day this window spans a year.
          key={tick.index}
          data-month-tick
          className="pointer-events-none absolute bottom-0 -translate-x-1/2 font-mono text-[10px] text-muted2"
          style={{ left: `${((x(tick.index) / width) * 100).toFixed(4)}%` }}
        >
          {tick.label}
        </span>
      ))}
    </div>
  );
}

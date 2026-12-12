import type { CompositionOut } from "@/lib/api";
import { money } from "../format";
import { monthTicks } from "../trend/monthTicks";
import { dayTotal } from "./day";

/**
 * Stacked areas: one band per group, one x step per day.
 *
 * Fed ABSOLUTE values and normalised here, so the share view and the
 * absolute view come off ONE series. Returning percentages from the server
 * would force the absolute view to fetch again or to back them out.
 *
 * Stretched with preserveAspectRatio="none" to fill its fluid card. The
 * polygons ARE distorted by that and it does not matter: a filled band has
 * no shape worth preserving. (The /ticker triangles could not do this --
 * there the shape IS the buy/sell encoding.) But SVG <text> comes out
 * horizontally squashed and STILL READABLE, so no rendering test would
 * catch it: axis labels are HTML positioned over the chart, and a static
 * test asserts the SVG holds no text at all.
 */

const W = 700;
const H = 230;

export type Axis = "share" | "abs";

export function CompositionStack({
  data,
  axis,
  markIndex,
  colorOf,
}: {
  data: CompositionOut;
  axis: Axis;
  /** Which point the ring below is showing, or null for none. */
  markIndex: number | null;
  /** Handed in, never derived here: `ringSegments` assigns colour by RANK,
   *  so a candidate set built from this page's own series would give an
   *  account a colour the accounts page does not. */
  colorOf: (group: string) => string;
}) {
  const { points, groups } = data;

  const totals = points.map((p) => dayTotal(p.groups));
  const peak = Math.max(...totals, 0) || 1;

  const x = (i: number) =>
    points.length < 2 ? 0 : (W * i) / (points.length - 1);

  /** Height of one day's stack in user units, before any group is drawn. */
  const scaleOf = (i: number) =>
    axis === "share" ? (totals[i] > 0 ? H / totals[i] : 0) : H / peak;

  // Cumulative offsets, one pass, so band n sits on top of bands 0..n-1.
  const below = points.map(() => 0);
  const bands = groups.map((group) => {
    const top: string[] = [];
    const bottom: string[] = [];
    points.forEach((point, i) => {
      const base = below[i];
      const value = (point.groups[group] ?? 0) * scaleOf(i);
      below[i] = base + value;
      bottom.push(`${x(i).toFixed(1)},${(H - base).toFixed(1)}`);
      top.push(`${x(i).toFixed(1)},${(H - base - value).toFixed(1)}`);
    });
    return { group, points: [...bottom, ...top.reverse()].join(" ") };
  });

  const ticks =
    axis === "share"
      ? [
          { at: 0, label: "100%" },
          { at: 50, label: "50%" },
          { at: 100, label: "0%" },
        ]
      : [
          { at: 0, label: money(peak) },
          { at: 50, label: money(peak / 2) },
          { at: 100, label: money(0) },
        ];

  return (
    <div className="relative mx-[18px] mt-4 mb-2 h-[230px] max-md:h-[170px]">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`按组的市值${axis === "share" ? "占比" : ""}随时间`}
        className="block h-full w-full"
      >
        {bands.map((band) => (
          <polygon
            key={band.group}
            data-layer={band.group}
            fill={colorOf(band.group)}
            points={band.points}
          />
        ))}

        {/* The day the ring below is showing. x() -- the SAME function the
            bands and the month labels use, not a second spelling of it. The
            sibling trend chart shipped a real misalignment from exactly
            that, and its test had copied the wrong assumption into its own
            expected value, so nothing went red.

            Drawn twice, dark then white-dashed on top, so it stays visible
            over any band colour without needing to know which one it
            crosses. */}
        {markIndex !== null && (
          <g>
            <line
              data-daymark
              x1={x(markIndex).toFixed(1)}
              x2={x(markIndex).toFixed(1)}
              y1="0"
              y2={H}
              stroke="var(--color-ink)"
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            />
            <line
              x1={x(markIndex).toFixed(1)}
              x2={x(markIndex).toFixed(1)}
              y1="0"
              y2={H}
              stroke="var(--color-surface)"
              strokeWidth="2"
              strokeDasharray="4 4"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        )}
      </svg>

      {/* Month labels, positioned with the SAME x() the bands use.
          Restating the scale here is how a sibling chart in this repository
          ended up with every label slightly off its own day -- and the test
          that "verified" it had copied the same wrong assumption.

          `monthTicks` comes from the trend page rather than a second
          spelling of "where do month labels go": three charts, one rule. */}
      {monthTicks(
        points.map((p) => ({
          day: p.day,
          portfolio: 0,
          benchmarks: {},
          break_before: false,
        })),
      ).map((tick) => (
        <span
          key={tick.index}
          data-xtick={tick.index}
          className="pointer-events-none absolute -bottom-4 -translate-x-1/2 font-mono text-[10px] text-muted2"
          style={{ left: `${((x(tick.index) / W) * 100).toFixed(3)}%` }}
        >
          {tick.label}
        </span>
      ))}

      {/* HTML, not <text>: see the module comment. */}
      {ticks.map((tick) => (
        <span
          key={tick.label}
          data-ytick
          className="absolute left-0 -translate-y-1/2 bg-surface pr-[5px] font-mono text-[10px] text-muted2"
          style={{ top: `${tick.at}%` }}
        >
          {tick.label}
        </span>
      ))}
    </div>
  );
}

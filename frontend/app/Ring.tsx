import Link from "next/link";

/**
 * A ring of arcs, and nothing else.
 *
 * Four of these ship: 190px on the overview, 280px under each of the two
 * tables, 196px in each detail panel. They differ in size, in centre text,
 * in whether the arcs navigate, and -- the part that matters -- in their
 * denominators, which are three different questions on the buckets page
 * alone. None of that belongs here. This component is handed segments that
 * already carry their colour and their share of whatever denominator the
 * caller chose, and it draws them.
 *
 * It was extracted from the overview's own ring rather than written beside
 * it. Two implementations of one drawing would drift, and this repo has
 * been blocked for exactly that shape before.
 *
 * Server-rendered SVG, no chart library and no client boundary: the arcs
 * are constants once the shares are known.
 */

/** The ring geometry from the design source: a 42-unit box, radius 15.9, so
 * the circumference is ~100 and a dasharray reads directly as a percentage.
 * The viewBox is the same at every size, so the centre text scales with the
 * ring instead of needing a size of its own. */
const R = 15.9;
const CIRC = 100;

export interface RingSegment {
  key: string;
  /** Used for the arc's accessible name. */
  label: string;
  /** Share of the caller's denominator, 0-100. */
  share: number;
  color: string;
  /** When present the arc is a link. Absent on the four rings added
   *  alongside a table, where the table is already the thing that
   *  navigates and a decorative-looking arc that clicks is worse than one
   *  that plainly does not. */
  href?: string;
}

/** Where each arc starts, walked once before rendering.
 *
 * Computed up front rather than accumulated inside the map: mutating a
 * variable across a render pass is a lint error here (error-level in this
 * repo), and it deserves to be -- the offsets are a pure function of the
 * shares.
 *
 * 25 is 12 o'clock on a circumference of 100, matching the design source.
 */
function offsets(segments: RingSegment[]): number[] {
  const out: number[] = [];
  let at = 25;
  for (const s of segments) {
    out.push(at);
    at = (at - s.share + CIRC) % CIRC;
  }
  return out;
}

export function Ring({
  segments,
  size,
  centerLabel,
  centerValue,
  className,
  ariaLabel = "分布环形图",
}: {
  segments: RingSegment[];
  size: number;
  centerLabel: string;
  centerValue: string;
  /** The caller's own classes, which is how the narrow-screen size is set.
   *  A literal such as `max-md:h-[200px]` has to appear in the calling
   *  file for Tailwind to emit it at all, so the shrink cannot be computed
   *  from `size` here. */
  className?: string;
  ariaLabel?: string;
}) {
  const starts = offsets(segments);

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 42 42"
      // `role="group"`, never `role="img"`: role="img" prunes the entire
      // subtree from the accessibility tree, which would leave any arc
      // links clickable with a mouse and invisible to a screen reader --
      // half the requirement, true only for sighted users.
      role="group"
      aria-label={ariaLabel}
      className={"flex-none " + (className ?? "")}
    >
      <circle cx="21" cy="21" r={R} fill="none" stroke="var(--color-hair)" strokeWidth="6" />
      {segments.map((s, i) => {
        const arc = (
          <circle
            data-slice={s.key}
            cx="21"
            cy="21"
            r={R}
            fill="none"
            stroke={s.color}
            strokeWidth="6"
            strokeDasharray={`${s.share} ${CIRC - s.share}`}
            strokeDashoffset={starts[i]}
          />
        );

        return s.href ? (
          <Link key={s.key} href={s.href} aria-label={`${s.label} ${s.share.toFixed(1)}%`}>
            {arc}
          </Link>
        ) : (
          <g key={s.key}>{arc}</g>
        );
      })}
      <text x="21" y="20" textAnchor="middle" className="fill-muted text-[2.6px]">
        {centerLabel}
      </text>
      <text x="21" y="24" textAnchor="middle" className="fill-ink font-mono text-[3.4px]">
        {centerValue}
      </text>
    </svg>
  );
}

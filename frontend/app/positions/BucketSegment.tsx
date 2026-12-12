import Link from "next/link";

import { BUCKET_LABELS } from "../buckets/summary";

/**
 * The bucket filter segment, shaped exactly like the account one.
 *
 * A bucket is the other grouping dimension over the same holdings, so it
 * gets the same control. It shipped first as a bare query parameter and
 * then as a chip that only appeared once a filter was already applied --
 * which made the state visible but still left it unpickable. There is no
 * chip any more: the highlight says which bucket is on, and showing one
 * state in two places is noise.
 *
 * Only buckets that hold something are listed, matching the buckets view.
 * Offering all seven invites the reader to click into an empty table.
 */
export function BucketSegment({
  buckets,
  counts,
  total,
  unclassified,
  active,
  carry,
}: {
  /** Bucket slugs that currently hold at least one position. */
  buckets: string[];
  counts: Record<string, number>;
  total: number;
  /** How many positions are unfiled. Absent or zero hides the item -- with
   *  every ticker filed, as production has, there is nothing to offer. */
  unclassified?: number;
  /** The active slug, or the literal "none". */
  active?: string;
  /** The other filters, carried through so picking a bucket does not
   *  silently clear them. */
  carry: Record<string, string | undefined>;
}) {
  const href = (bucket?: string) => {
    const sp = new URLSearchParams();
    for (const [k, v] of Object.entries(carry)) if (v) sp.set(k, v);
    if (bucket) sp.set("bucket", bucket);
    const s = sp.toString();
    return s ? `/positions?${s}` : "/positions";
  };

  const seg = (on: boolean) =>
    "inline-flex h-[30px] flex-none items-center gap-1.5 whitespace-nowrap rounded-md px-[11px] text-[12.5px] " +
    (on ? "bg-surface font-medium text-ink shadow-sm" : "text-muted");

  return (
    <div className="flex flex-none items-center gap-1.5 max-md:max-w-full max-md:overflow-x-auto">
      {/* Labelled, unlike the account segment: on this bar 全部 alone would
          be the second control claiming that word. */}
      <span className="flex-none font-mono text-[11px] tracking-[.09em] text-muted2">
        桶
      </span>
      <div className="flex flex-none items-center rounded-lg border border-hair bg-page p-0.5">
      <Link
        href={href(undefined)}
        aria-current={active === undefined ? true : undefined}
        className={seg(active === undefined)}
      >
        全部桶
        <span className="font-mono text-[10.5px] text-muted2">{total}</span>
      </Link>
      {buckets.map((b) => (
        <Link
          key={b}
          href={href(b)}
          aria-current={active === b ? true : undefined}
          className={seg(active === b)}
        >
          {BUCKET_LABELS[b] ?? b}
          <span className="font-mono text-[10.5px] text-muted2">{counts[b]}</span>
        </Link>
      ))}
      {unclassified !== undefined && unclassified > 0 && (
        <Link
          href={href("none")}
          aria-current={active === "none" ? true : undefined}
          className={seg(active === "none") + " text-warnFg"}
        >
          未分类
          <span className="font-mono text-[10.5px]">{unclassified}</span>
        </Link>
      )}
      </div>
    </div>
  );
}

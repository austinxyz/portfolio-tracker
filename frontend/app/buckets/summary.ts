import type { AnnualGroup, Position } from "@/lib/api";
import { accountMoney, dayOf, type AccountMoney } from "../accounts/money";
import { present } from "../overview/reconcile";

/**
 * The seven, in the owner's language.
 *
 * The slug is what travels in the URL, the database CHECK and the MCP
 * argument; the label is what the page shows. Keeping the two apart is why
 * `小盘/投机` can carry a slash at all.
 */
export const BUCKET_LABELS: Record<string, string> = {
  broad: "宽基",
  blue_chip: "蓝筹",
  thematic: "赛道仓",
  speculative: "小盘/投机",
  locked: "锁定大仓",
  china: "中国",
  leveraged: "杠杆",
};

/**
 * Which buckets the positions actually occupy, for the filter segment.
 *
 * Order is BUCKET_LABELS', not by size: ordering by count would reshuffle
 * the filter bar every time prices move, so the same bucket would sit
 * somewhere different on each visit.
 */
export function bucketsOf(positions: Position[]): {
  buckets: string[];
  counts: Record<string, number>;
  unclassified: number;
} {
  const counts: Record<string, number> = {};
  let unclassified = 0;
  for (const p of positions) {
    if (p.bucket === null) unclassified += 1;
    else counts[p.bucket] = (counts[p.bucket] ?? 0) + 1;
  }
  const known = Object.keys(BUCKET_LABELS).filter((b) => counts[b] !== undefined);
  // A slug the database allows but this build has no label for still has to
  // be reachable -- it is a real filter over real rows.
  const unknown = Object.keys(counts).filter((b) => !(b in BUCKET_LABELS)).sort();
  return { buckets: [...known, ...unknown], counts, unclassified };
}

/** Matches the backend's own key for a ticker with no bucket row. */
const UNCLASSIFIED = "unclassified";

export interface BucketRow extends AccountMoney {
  bucket: string;
  label: string;
  /** Share of the SEVEN buckets' priced market value. Named `share`, not
   *  `pct`: AccountMoney's `pct` is the unrealised percentage, and one
   *  object carrying two meanings of the same word is how a wrong number
   *  reads as a right one. The accounts table's share has a DIFFERENT
   *  denominator (every account), which is why both pages say what theirs
   *  is. */
  /** Null on a bucket with no holdings: it has no share of the seven's
   *  priced value, and 0.0% is a CLAIM -- that it is 0% of the portfolio --
   *  rather than "the question does not arise". Same distinction the
   *  unclassified line has always made by passing null here. */
  share: number | null;
  /** This year, against the year-start mark. Null when /annual has not
   *  answered -- NOT 0, which would claim the bucket went nowhere. */
  year: number | null;
  /** True when this bucket has no held positions and exists only because it
   *  earned something this year. Its money columns are all null. */
  emptied: boolean;
}

export interface BucketSummary {
  buckets: BucketRow[];
  /** Priced market value across the seven. The denominator of every `pct`. */
  classifiedValue: number;
  unclassified: AccountMoney;
  /** This year for everything unbucketed, held or long since sold. Drives
   *  whether the unclassified line renders at all: production's nine
   *  unbucketed lots are ALL closed, so `unclassified.count` is 0 and the
   *  old condition hid this money entirely. */
  unclassifiedYear: number | null;
  /** The endpoint's own total, not a sum of the rows -- an independent
   *  figure is what makes a lot that reached no group visible. */
  yearTotal: number | null;
  /** Day figures across every position on the page, filed or not -- the
   *  totals row. Computed from the same helper as the rows above it. */
  day: { dayChange: number | null; dayComparable: number; dayPct: number | null };
  /** Every position on the page, for the totals row's own money. */
  all: AccountMoney;
}

/** An empty money row: a bucket with no holdings has no market value, no
 *  cost and no share. Zero would be a claim that it is worth nothing. */
const NO_MONEY: AccountMoney = {
  count: 0,
  priced: 0,
  missing: 0,
  value: null,
  basis: null,
  unrealized: null,
  pct: null,
  dayChange: null,
  dayComparable: 0,
  dayPct: null,
};

export function summariseBuckets(
  positions: Position[],
  byBucket: AnnualGroup[] | null = null,
): BucketSummary {
  const members = new Map<string, Position[]>();
  const unfiled: Position[] = [];
  for (const p of positions) {
    if (p.bucket === null) unfiled.push(p);
    else members.set(p.bucket, [...(members.get(p.bucket) ?? []), p]);
  }

  // Through accountMoney, not a second summation. "The cost of a group"
  // has one correct definition -- priced positions only, because pairing a
  // partial market value with a complete cost reports a loss nobody has --
  // and two implementations of it would disagree exactly where it matters,
  // with nothing in the numbers to say which one ran.
  // The annual cut, keyed the same way. `present` rather than a null check:
  // the two halves of this app deploy separately, so the failure in that
  // window is a MISSING KEY and `undefined !== null` is true.
  const years = new Map(
    (Array.isArray(byBucket) ? byBucket : []).map((g) => [g.name, g]),
  );
  const yearOf = (bucket: string): number | null => {
    if (byBucket === null) return null;
    const g = years.get(bucket);
    return g && present(g.total) ? g.total : null;
  };

  const rows: BucketRow[] = [...members].map(([bucket, ps]) => ({
    bucket,
    label: BUCKET_LABELS[bucket] ?? bucket,
    share: 0,
    year: yearOf(bucket),
    emptied: false,
    ...accountMoney(ps),
  }));

  // A bucket that earned this year and holds nothing now exists only here.
  // Those lots are often the year's largest -- annual-performance says so
  // itself -- and without this row their P&L has nowhere to go and the
  // column stops adding back to the total.
  for (const g of years.keys()) {
    if (g === UNCLASSIFIED || members.has(g)) continue;
    rows.push({
      bucket: g,
      label: BUCKET_LABELS[g] ?? g,
      share: 0,
      year: yearOf(g),
      emptied: true,
      ...NO_MONEY,
    });
  }

  const buckets = rows.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  const classifiedValue = buckets.reduce((sum, b) => sum + (b.value ?? 0), 0);
  for (const b of buckets) {
    // An emptied bucket keeps its null. The guard is `b.value === null`
    // rather than `b.emptied` so the two cannot drift: the share exists
    // exactly when there is a priced value to take a share OF.
    b.share =
      b.value === null ? null : classifiedValue ? (b.value / classifiedValue) * 100 : 0;
  }
  return {
    buckets,
    classifiedValue,
    unclassified: accountMoney(unfiled),
    unclassifiedYear: yearOf(UNCLASSIFIED),
    yearTotal:
      byBucket === null
        ? null
        : [...years.values()].reduce((n, g) => n + (present(g.total) ? g.total : 0), 0),
    day: dayOf(positions),
    all: accountMoney(positions),
  };
}

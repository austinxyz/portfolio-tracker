import type { Position, Trade } from "@/lib/api";
import { BUCKET_LABELS } from "../buckets/summary";

/**
 * Filing ledger rows under buckets.
 *
 * Buckets are keyed on the TICKER (`ticker_buckets` has its primary key
 * there, because a bucket answers "what is this security" and the same
 * ticker is held in two accounts on production). A trade row carries a lot,
 * not a bucket, so the backend has no way to filter by one — the map is
 * built here from the positions the page already fetches.
 *
 * The map must be built from ALL lots, not the active ones. A ticker sold
 * down to zero keeps every trade it ever had and loses its active lot; a
 * map built the default way reports those rows as unfiled, for a ticker
 * that is filed perfectly well.
 */

/** The value the URL uses for "show me the ones nobody has filed".
 *
 * A sentinel rather than an empty string: `bucket=` in a URL is
 * indistinguishable from "no bucket asked for", and those two mean opposite
 * things here. */
export const UNFILED = "none";

export function bucketMap(positions: Position[]): Map<string, string | null> {
  const out = new Map<string, string | null>();
  for (const p of positions) {
    // First writer wins only when it knows something. Two lots of one
    // ticker in two accounts carry the same bucket by construction, but a
    // row whose bucket is null must not overwrite one that has it.
    if (out.get(p.ticker) == null) out.set(p.ticker, p.bucket);
  }
  return out;
}

export function filterByBucket(
  trades: Trade[],
  map: Map<string, string | null>,
  bucket: string | undefined,
): Trade[] {
  if (!bucket) return trades;
  if (bucket === UNFILED) {
    // A ticker the map has never heard of is unfiled too — not an error.
    return trades.filter((t) => (map.get(t.ticker) ?? null) === null);
  }
  return trades.filter((t) => map.get(t.ticker) === bucket);
}

export interface BucketOption {
  value: string;
  label: string;
  count: number;
}

/**
 * The chips the filter bar should offer, derived from the ledger in hand.
 *
 * Not the seven slugs: a bucket nothing was ever traded in is a chip that
 * always returns an empty table. Order follows BUCKET_LABELS rather than
 * size, so the same bucket sits in the same place on every visit.
 *
 * The unfiled option appears ONLY when something is unfiled. An
 * ever-present "未分类 0" reads as a task to go and do something rather
 * than as an empty filter -- and on production, where every ticker is
 * filed, it would be the only state anyone ever saw.
 */
export function bucketOptions(
  trades: Trade[],
  map: Map<string, string | null>,
): BucketOption[] {
  const counts = new Map<string, number>();
  for (const t of trades) {
    const key = map.get(t.ticker) ?? UNFILED;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }

  const filed = Object.keys(BUCKET_LABELS)
    .filter((slug) => counts.has(slug))
    .map((slug) => ({ value: slug, label: BUCKET_LABELS[slug], count: counts.get(slug)! }));

  const unfiled = counts.get(UNFILED);
  return unfiled === undefined
    ? filed
    : [...filed, { value: UNFILED, label: "未分类", count: unfiled }];
}

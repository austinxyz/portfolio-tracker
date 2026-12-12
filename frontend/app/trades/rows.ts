import type { Trade } from "@/lib/api";
import { filterByBucket } from "./buckets";

/**
 * What the ledger page puts on screen, and the order it gets there in.
 *
 * ORDER IS THE REQUIREMENT, not an implementation detail:
 *
 *   backend filters (direction / account / dates / ticker)
 *     -> bucket predicate, here, because buckets are keyed on the ticker
 *        and the backend cannot filter by one
 *       -> slice, LAST
 *
 * Slicing anywhere earlier makes the page length depend on the bucket
 * condition: fifty rows asked for, twelve delivered, and a total that
 * describes neither the page nor the result.
 *
 * Out-of-range paging is settled here rather than where the URL is read,
 * because it needs the row count. `page=99` of three pages is a dropped
 * condition like any other -- rendering an empty table instead would read
 * as "nothing matched this filter".
 */

export interface RowView {
  rows: Trade[];
  /** Rows after every filter, before the slice. */
  total: number;
  pages: number;
  /** The page actually shown, which is not always the one asked for. */
  page: number;
  /** "第 1–50 笔，共 128 笔", or "0 笔" when nothing matched. */
  label: string;
  /** Set only when the requested page did not exist. */
  problem: string | null;
}

export function visibleRows(
  trades: Trade[],
  map: Map<string, string | null>,
  query: { page: number; per: number; bucket?: string },
): RowView {
  const filtered = filterByBucket(trades, map, query.bucket);
  const total = filtered.length;

  // An empty result is one empty page, not zero pages: "page 1 of 0" would
  // make a legitimately empty filter look like a broken one.
  const pages = Math.max(1, Math.ceil(total / query.per));
  const asked = query.page;
  const page = asked > pages ? 1 : asked;
  const problem =
    asked > pages ? `第 ${asked} 页不存在（共 ${pages} 页），已回到第 1 页` : null;

  const start = (page - 1) * query.per;
  const rows = filtered.slice(start, start + query.per);

  const label =
    total === 0 ? "0 笔" : `第 ${start + 1}–${start + rows.length} 笔，共 ${total} 笔`;

  return { rows, total, pages, page, label, problem };
}

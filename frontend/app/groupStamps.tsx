import type { Position } from "@/lib/api";
import { quoteStamp } from "./quote";
import { STALE_AFTER_DAYS } from "./tokens";

/**
 * What a grouped table's two money columns are as-of.
 *
 * Both figures on those tables look exactly the same whether the quotes
 * are today's or a week old, which is the whole reason the sidebar carries
 * a quote stamp. The grouped views aggregate over many positions, so they
 * need the same caption at their own scope.
 *
 * The day pair is read off the positions rather than fetched from the
 * portfolio summary. The summary carries `day_as_of` / `day_prev_as_of`
 * precisely so a caller can SEE when two requests straddled a trading day
 * -- fetching it here just to caption a table would manufacture that
 * inconsistency instead of exposing one.
 */
export interface GroupStamps {
  quote: { asOf: string | null; ageDays: number | null; olderCount: number };
  /** Null when no position in the group has a comparable prior day. Not a
   *  pair of blanks: the caption has to say there was no comparison. */
  day: { asOf: string; prevAsOf: string } | null;
  /**
   * Positions with no comparable prior day. Reported here rather than on
   * each row: three lines in a day cell measure 52px against the table's
   * 46px, and only on the rows that have all three.
   *
   * It has to be reported SOMEWHERE. An incomparable position contributes
   * zero to the day total either way, so skipping it and adding it as zero
   * print the same money -- this count is the only place the two differ.
   */
  incomparable: number;
}

export function groupStamps(positions: Position[]): GroupStamps {
  const quote = quoteStamp(positions);
  // Any comparable position will do: the backend resolves ONE pair of days
  // for the whole response, so every comparable row carries the same two.
  // Truthiness, not `!== null`. The field is typed `string | null`, but a
  // backend deployed a moment behind the frontend omits the key entirely --
  // Vercel and Render deploy independently, so that window is a normal
  // occurrence rather than an edge case. `undefined !== null` is true, and
  // the caption read "2026-08-11 比 undefined".
  const compared = positions.find((p) => p.prev_price_as_of && p.price_as_of);
  return {
    quote,
    day: compared
      ? { asOf: compared.price_as_of!, prevAsOf: compared.prev_price_as_of! }
      : null,
    incomparable: positions.filter((p) => p.day_change === null).length,
  };
}

/**
 * The caption line. A `<caption>` rather than a div above the table: it
 * belongs to the table, and it cannot push the 46px rows around -- adding a
 * third line inside a cell once grew only the annotated rows to 53px, which
 * no test could see because jsdom does not lay out.
 */
export function GroupStampLine({
  positions,
  shareNote,
}: {
  positions: Position[];
  /**
   * What this table's 占比 column is a share OF.
   *
   * Both grouped tables have a column by that name and their denominators
   * differ -- the buckets page divides by the seven buckets, the accounts
   * page by every account. One name over two meanings, with every
   * individual number looking reasonable, is the worst shape this console
   * has recorded, so each table states its own here rather than leaving it
   * to a code comment nobody reading the page can see.
   */
  shareNote?: string;
}) {
  const { quote, day, incomparable } = groupStamps(positions);
  const stale = quote.ageDays !== null && quote.ageDays > STALE_AFTER_DAYS;

  return (
    <caption className="caption-top px-3.5 pb-1.5 pt-2 text-left font-mono text-[10.5px] text-muted">
      <span {...(stale ? { "data-stale": "" } : {})} className={stale ? "text-warn-fg" : ""}>
        市值{quote.asOf === null ? " 无报价" : ` 报价 ${quote.asOf}`}
        {/* Never a lone date when the quotes disagree: the count is what
            makes the sentence true on both halves of the value range. */}
        {quote.olderCount > 0 && ` · ${quote.olderCount} 个更旧`}
      </span>
      <span className="px-1.5 text-muted2">·</span>
      <span>
        当日 {day === null ? "无可比交易日" : `${day.asOf} 比 ${day.prevAsOf}`}
        {day !== null && incomparable > 0 && ` · ${incomparable} 无对比日`}
      </span>
      {shareNote !== undefined && (
        <>
          <span className="px-1.5 text-muted2">·</span>
          <span>{shareNote}</span>
        </>
      )}
    </caption>
  );
}

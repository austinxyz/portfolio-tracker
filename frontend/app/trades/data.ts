import { fetchTrades, type Trade } from "@/lib/api";
import { readTradeQuery, tradeRequest, type Dropped, type TradeQuery } from "./query";

/**
 * Everything the trades page does before it renders.
 *
 * Extracted from the page so the wiring is testable. The two halves
 * underneath — readTradeQuery and tradeRequest — were each easy to test
 * and each correct on their own; what shipped a bug on the positions page
 * last round was the seam between two correct pieces, so the seam is what
 * this covers.
 *
 * The invariant: a condition the backend would answer 400 to is dropped
 * from the REQUEST, and the request still goes out. Never "skip the
 * fetch" — the ledger has to render either way, and a page that renders
 * nothing is the failure this exists to prevent.
 */
export async function loadTrades(
  sp: Record<string, string | string[] | undefined>,
): Promise<{
  trades: Trade[];
  query: TradeQuery;
  problem: string | null;
  dropped: Dropped;
}> {
  const { query, problem, dropped } = readTradeQuery(sp);
  const trades = await fetchTrades(tradeRequest(query));
  return { trades, query, problem, dropped };
}

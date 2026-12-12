import type { Position } from "@/lib/api";
import { groupStamps } from "../groupStamps";

/**
 * The line under the page title, naming both days the figures rest on.
 *
 * The sidebar's quote stamp names the day prices come from; it cannot name
 * the day they are compared against, because that lives on the positions
 * themselves. Derived from the same helper the grouped tables caption with,
 * so the two surfaces cannot disagree about which days these are.
 */
export function positionsSubtitle(positions: Position[]): string {
  const { quote, day } = groupStamps(positions);
  const price = quote.asOf === null ? "暂无报价" : `现价为 ${quote.asOf} 收盘`;
  // Never a fabricated second date: "compared against nothing" is a real
  // state here, and printing one day twice would read as a flat market.
  const compared = day === null ? "当日盈亏无可比交易日" : `当日盈亏对比 ${day.prevAsOf} 收盘`;
  return `${price}，${compared}。点任一行看交易记录和止盈止损位。`;
}

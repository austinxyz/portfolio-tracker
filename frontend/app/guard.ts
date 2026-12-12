import type { Position } from "@/lib/api";
import { NEAR_BAND } from "./tokens";

/**
 * Where a position sits relative to the stop and target its owner set.
 *
 * Shared by the overview's alerts and the positions table so the two cannot
 * disagree about what "approaching" means.
 */
export type Guard =
  | "unquoted"
  | "belowStop"
  | "nearStop"
  | "nearTarget"
  | "inBand"
  | "unset";

export const GUARD_LABEL: Record<Guard, string> = {
  unquoted: "无报价",
  belowStop: "跌破 stop",
  nearStop: "接近 stop",
  nearTarget: "接近 target",
  inBand: "区间内",
  unset: "未设",
};

/**
 * Only `target1` participates. `target2` is a second, further target and
 * folding it in would need a rule for which one "approaching" refers to —
 * and nothing constrains target1 < target2, so that rule would have an
 * undefined case on real data.
 */
export function guardOf(p: Position): Guard {
  // No price means nothing can be judged. This has to come first: with
  // price null, every comparison below is false, and the position would
  // quietly report "inBand" — a reassuring answer derived from no data.
  if (p.price === null) return "unquoted";

  const hasStop = p.stop !== null;
  // A target of 0 is excluded rather than treated as unset. `price >= 0 *
  // 0.92` is true for every price there is, so a position with target1 = 0
  // would permanently claim to be approaching its target.
  //
  // The mirror image does not arise for stop: `price <= 0` is false for
  // every real price, so stop = 0 needs no special case -- which is just as
  // well, since a stop of 0 is a legitimate instruction and must not be
  // collapsed into "unset".
  const hasTarget = p.target1 !== null && p.target1 > 0;

  if (!hasStop && !hasTarget) return "unset";
  if (hasStop && p.price <= p.stop!) return "belowStop";
  if (hasTarget && p.price >= p.target1! * (1 - NEAR_BAND)) return "nearTarget";
  if (hasStop && p.price <= p.stop! * (1 + NEAR_BAND)) return "nearStop";
  return "inBand";
}

/** The guards worth interrupting the owner about. */
export function isAlerting(g: Guard): boolean {
  return g === "belowStop" || g === "nearStop" || g === "nearTarget";
}

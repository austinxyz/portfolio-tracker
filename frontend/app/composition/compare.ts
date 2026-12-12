import { dayTotal } from "./day";

/**
 * The rows behind the two rings and the table between them.
 *
 * Built once, here, and handed to all three. That is what makes two of this
 * page's requirements structural instead of rules to remember: both rings
 * fold the same set because there is one fold, and both table layouts show
 * the same figures because there is one array.
 *
 * A row's two sides are `number | null`, never `undefined`. A group the day
 * did not hold is null, and null renders as a dash; a group the day held at
 * zero is 0, and zero renders as money. Those are different claims, and a
 * falsy check folds them together -- which is why every test below asks
 * `=== null` rather than truthiness.
 */

/** The key the folded row carries. A sentinel, matching `palette.ts` so the
 *  rings on this console spell "everything else" the same way. */
export const REST_KEY = "__rest__";

export interface CompareRow {
  key: string;
  label: string;
  color: string;
  /** Absolute value on the selected day, or null if it held none. */
  a: number | null;
  /** Absolute value on the latest priced day, or null. */
  b: number | null;
  /** Percent of that side's total. null exactly when the side is null. */
  shareA: number | null;
  shareB: number | null;
  /** shareB - shareA in points, or null when either side is absent.
   *  Going from "not in the portfolio" to 18% is not "+18 points". */
  delta: number | null;
}

export interface CompareResult {
  rows: CompareRow[];
  totalA: number;
  totalB: number;
}

export function compareRows({
  groups,
  a,
  b,
  colorOf,
  restColor,
  labelOf,
}: {
  /** Every group in the window, in the fixed layer order. Used AS GIVEN --
   *  not re-sorted -- so the table's rows, the stack's layers and both rings'
   *  segments come out in one order. */
  groups: string[];
  a: Record<string, number>;
  b: Record<string, number>;
  colorOf: (group: string) => string;
  /** The colour the caller uses for "everything else". Passed rather than
   *  inferred: which value means that is the caller's decision. */
  restColor: string;
  labelOf: (group: string) => string;
}): CompareResult {
  const totalA = dayTotal(a);
  const totalB = dayTotal(b);

  // `in`, not a truthiness or `> 0` check: the server omits a group the day
  // did not hold rather than sending zero, so the key's presence IS the
  // question being asked.
  const present = groups.filter((group) => group in a || group in b);
  const kept = present.filter((group) => colorOf(group) !== restColor);
  const folded = present.filter((group) => colorOf(group) === restColor);

  const sum = (source: Record<string, number>, members: string[]) => {
    const hit = members.filter((group) => group in source);
    return hit.length === 0 ? null : hit.reduce((t, group) => t + source[group], 0);
  };

  const bare: { key: string; label: string; color: string; a: number | null; b: number | null }[] =
    kept.map((group) => ({
      key: group,
      label: labelOf(group),
      color: colorOf(group),
      a: group in a ? a[group] : null,
      b: group in b ? b[group] : null,
    }));

  if (folded.length === 1) {
    bare.push({
      key: folded[0],
      label: labelOf(folded[0]),
      color: restColor,
      a: folded[0] in a ? a[folded[0]] : null,
      b: folded[0] in b ? b[folded[0]] : null,
    });
  } else if (folded.length > 1) {
    bare.push({
      key: REST_KEY,
      label: `其他 ${folded.length} 个`,
      color: restColor,
      a: sum(a, folded),
      b: sum(b, folded),
    });
  }

  const share = (value: number | null, total: number) =>
    value === null || total <= 0 ? null : (value / total) * 100;

  const rows: CompareRow[] = bare.map((row) => {
    const shareA = share(row.a, totalA);
    const shareB = share(row.b, totalB);
    return {
      ...row,
      shareA,
      shareB,
      delta: shareA === null || shareB === null ? null : shareB - shareA,
    };
  });

  return { rows, totalA, totalB };
}

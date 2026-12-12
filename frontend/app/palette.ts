import { CATEGORICAL, TOKENS } from "./tokens";

/**
 * Which colour each group in a ring gets.
 *
 * These rings carry no legend — the table above each one is the legend, and
 * a coloured dot on every row is the only thing connecting a row to its arc.
 * Two consequences, both load-bearing rather than tidy:
 *
 * COLOUR FOLLOWS THE GROUP, NOT THE ROW. The same accounts appear in two
 * orders in this console: the ring draws them by priced value descending,
 * the accounts table lists them by name (the backend's order, which the
 * frontend deliberately does not re-sort). Assigning by row index gives one
 * account two colours, and with no legend there is nothing to correct it.
 * So the order is decided ONCE, here, and callers look colours up by key.
 *
 * NO TWO ARCS SHARE A COLOUR. The palette has seven entries; wrapping
 * around it makes the eighth arc match the first, and a reader has no way
 * to tell which row that arc belongs to. Past the palette, the largest
 * groups keep their own colour and the remainder becomes one neutral
 * segment. Rows folded into it still get a dot — they have an arc, just a
 * shared one — which is what separates them from a group that has no arc
 * at all.
 */

/** The remainder segment's colour. Deliberately NOT one of CATEGORICAL:
 *  "other" is not a category, and a categorical colour would read as one. */
export const REST_COLOR = TOKENS.rest;

/** The key the remainder segment carries. A sentinel, not a group name. */
export const REST_KEY = "__rest__";

export interface Segment {
  key: string;
  value: number;
  color: string;
  /** How many groups this segment stands for. 1 except on the remainder. */
  count: number;
}

export interface Ring {
  /** Largest first. At most CATEGORICAL.length entries. */
  segments: Segment[];
  /** The colour for any key that was handed in, including those folded
   *  into the remainder. Unknown keys get the remainder colour rather than
   *  undefined: a dot is better than a blank when the row is really there. */
  colorOf: (key: string) => string;
}

export function ringSegments(groups: { key: string; value: number }[]): Ring {
  const ordered = [...groups].sort((a, b) => b.value - a.value);

  const fits = ordered.length <= CATEGORICAL.length;
  // One fewer than the palette, so the remainder segment has a colour of its
  // own to sit beside.
  const kept = fits ? ordered : ordered.slice(0, CATEGORICAL.length - 1);
  const rest = fits ? [] : ordered.slice(CATEGORICAL.length - 1);

  const segments: Segment[] = kept.map((g, i) => ({
    key: g.key,
    value: g.value,
    color: CATEGORICAL[i],
    count: 1,
  }));

  if (rest.length > 0) {
    segments.push({
      key: REST_KEY,
      value: rest.reduce((sum, g) => sum + g.value, 0),
      color: REST_COLOR,
      count: rest.length,
    });
  }

  const byKey = new Map(kept.map((g, i) => [g.key, CATEGORICAL[i]]));

  return {
    segments,
    colorOf: (key) => byKey.get(key) ?? REST_COLOR,
  };
}

/**
 * Which holdings the trend page is showing.
 *
 * ONE query key carrying a prefixed value, not two keys. Two keys would
 * make "both set at once" a state the URL can express, which then needs a
 * precedence rule -- and a precedence rule is a thing readers get wrong.
 * One key rules it out.
 *
 * The key is `slice` and deliberately not `account`, `acct` or `bucket`:
 * each already means something on another page. This console has shipped
 * one key serving two purposes before, where opening a holding also
 * filtered the table beneath it; both sides had passing tests and only a
 * click in a real browser showed it.
 *
 * Mirrors `parse_slice` in backend/app/services/trend.py, down to the
 * fallback: malformed input yields the whole portfolio rather than an
 * error, because a URL is external input and a stale bookmark must not
 * become an error page.
 */

export const SLICE_KEY = "slice";

export type Slice =
  | { kind: "all" }
  | { kind: "account"; value: string }
  | { kind: "bucket"; value: string };

const PREFIXES: Record<string, "account" | "bucket"> = {
  acct: "account",
  bucket: "bucket",
};

export function parseSlice(raw: string | null | undefined): Slice {
  if (!raw || raw === "all") return { kind: "all" };

  // Split ONCE: an account name is free text and may contain a colon.
  const at = raw.indexOf(":");
  if (at < 0) return { kind: "all" };

  const kind = PREFIXES[raw.slice(0, at)];
  const value = raw.slice(at + 1);
  if (!kind || !value) return { kind: "all" };

  return { kind, value };
}

/** The parameter value for a slice, or null when it should be omitted.
 *
 * Null rather than `"all"` so the default page has one URL instead of two
 * that look different and mean the same thing. */
export function sliceParam(slice: Slice): string | null {
  if (slice.kind === "all") return null;
  return `${slice.kind === "account" ? "acct" : "bucket"}:${slice.value}`;
}

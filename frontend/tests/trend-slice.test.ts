/**
 * The trend page's slice parameter.
 *
 * Its own key, deliberately not `account`, `acct` or `bucket`. Those
 * already carry meanings on other pages, and this console has already
 * shipped a bug where one key served two purposes -- the positions page
 * used `account` both to select a row and to filter the table, so opening
 * a holding silently filtered the table to that account. Both sides had
 * passing unit tests. It was visible only by clicking in a real browser.
 *
 * The format is mirrored on the backend (`parse_slice` in
 * app/services/trend.py). Two languages means two implementations, which
 * this repository normally refuses -- so the format is pinned here and
 * there against the same cases, and the fallback behaviour is identical:
 * malformed input yields the whole portfolio rather than an error, because
 * a URL is external input and a stale bookmark must not become an error
 * page.
 */

import { describe, it, expect } from "vitest";

import { SLICE_KEY, parseSlice, sliceParam } from "@/app/trend/slice";

describe("reading the parameter", () => {
  it("defaults to the whole portfolio", () => {
    expect(parseSlice(null)).toEqual({ kind: "all" });
    expect(parseSlice(undefined)).toEqual({ kind: "all" });
    expect(parseSlice("all")).toEqual({ kind: "all" });
  });

  it("reads an account", () => {
    expect(parseSlice("acct:Roth IRA")).toEqual({ kind: "account", value: "Roth IRA" });
  });

  it("reads a bucket", () => {
    expect(parseSlice("bucket:china")).toEqual({ kind: "bucket", value: "china" });
  });

  it("keeps a colon inside an account name", () => {
    // Split once. Account names are free text and one of them may well
    // contain a colon; splitting on every one would truncate it.
    expect(parseSlice("acct:A:B")).toEqual({ kind: "account", value: "A:B" });
  });

  it.each(["", "acct:", "bucket:", "wat", "wat:china", "acct"])(
    "falls back to the whole portfolio for %o",
    (raw) => {
      expect(parseSlice(raw)).toEqual({ kind: "all" });
    },
  );
});

describe("writing the parameter", () => {
  it("round-trips every slice it can produce", () => {
    // The two halves are written separately and could drift; this is the
    // only thing that says they agree.
    for (const slice of [
      { kind: "all" } as const,
      { kind: "account", value: "Roth IRA" } as const,
      { kind: "bucket", value: "china" } as const,
    ]) {
      expect(parseSlice(sliceParam(slice))).toEqual(slice);
    }
  });

  it("omits the parameter entirely for the default", () => {
    // A URL carrying `?slice=all` and one carrying nothing must not be two
    // different-looking links to the same page.
    expect(sliceParam({ kind: "all" })).toBeNull();
  });
});

describe("the key itself", () => {
  it("is none of the keys other pages already use", () => {
    // Static, because the collision it guards against is invisible to any
    // behavioural test: two features reading one key both work in
    // isolation.
    expect(SLICE_KEY).not.toBe("account");
    expect(SLICE_KEY).not.toBe("acct");
    expect(SLICE_KEY).not.toBe("bucket");
    expect(SLICE_KEY).toBe("slice");
  });
});

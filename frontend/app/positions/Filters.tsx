import Link from "next/link";

import { AccountSegment } from "../AccountSegment";
import { BucketSegment } from "./BucketSegment";
import type { GuardFilter } from "./query";

/**
 * The filter bar. Every control is a link, not a form.
 *
 * State lives in the URL so a filtered view can be reloaded and shared, and
 * so the page stays a Server Component — a client-side filter would need
 * its own fetch path, bypassing the timeout wrapper in lib/api and the
 * error boundary along with it.
 */

interface Params {
  account?: string;
  q?: string;
  guard?: GuardFilter;
  /** A bucket slug, or the literal "none" for the unclassified positions. */
  bucket?: string;
}

function href(base: Params, patch: Partial<Params>): string {
  const next = { ...base, ...patch };
  const sp = new URLSearchParams();
  // A selected position is dropped whenever the filters change: it may no
  // longer be in the result, and a detail panel showing a row that is not
  // in the table beside it reads as a bug.
  // `acct`, not `account`: the selection owns `account`, and sharing the
  // key made opening a position filter the table to it.
  if (next.account) sp.set("acct", next.account);
  if (next.q) sp.set("q", next.q);
  if (next.guard && next.guard !== "all") sp.set("guard", next.guard);
  if (next.bucket) sp.set("bucket", next.bucket);
  const s = sp.toString();
  return s ? `/positions?${s}` : "/positions";
}

const chip = (on: boolean) =>
  "h-[26px] rounded-lg border px-[9px] text-[11.5px] font-medium leading-[24px] " +
  (on ? "border-brand bg-[#dcfce7] text-[#166534]" : "border-hair bg-surface text-muted");

export function Filters({
  params,
  accounts,
  counts,
  buckets,
  bucketCounts,
  unclassified,
  shown,
  total,
}: {
  params: Params;
  accounts: string[];
  counts: Record<string, number>;
  /** Bucket slugs that hold something, in the canonical order. */
  buckets: string[];
  bucketCounts: Record<string, number>;
  /** Unfiled positions. Zero hides the segment's 未分类 item. */
  unclassified: number;
  shown: number;
  total: number;
}) {
  const guard = params.guard ?? "all";
  const isFiltered = shown !== total;

  return (
    <div className="flex flex-none flex-wrap items-center gap-2.5 border-b border-hair bg-surface px-[22px] py-[11px] max-md:px-3">
      <AccountSegment
        basePath="/positions"
        accounts={accounts}
        counts={counts}
        total={total}
        active={params.account}
        carry={{
          q: params.q,
          guard: params.guard === "all" ? undefined : params.guard,
          bucket: params.bucket,
        }}
      />

      <BucketSegment
        buckets={buckets}
        counts={bucketCounts}
        total={total}
        unclassified={unclassified}
        active={params.bucket}
        carry={{
          acct: params.account,
          q: params.q,
          guard: params.guard === "all" ? undefined : params.guard,
        }}
      />

      <form action="/positions" className="flex-none max-md:w-full">
        {params.account && <input type="hidden" name="acct" value={params.account} />}
        {params.guard && params.guard !== "all" && (
          <input type="hidden" name="guard" value={params.guard} />
        )}
        {params.bucket && <input type="hidden" name="bucket" value={params.bucket} />}
        <input
          name="q"
          defaultValue={params.q ?? ""}
          placeholder="搜索代码"
          aria-label="搜索代码"
          className="h-9 w-[210px] rounded-lg border border-hair bg-surface px-3 text-[13px] text-ink outline-none max-md:w-full"
        />
      </form>

      <div className="flex items-center gap-1.5 border-l border-hair pl-2.5 max-md:border-l-0 max-md:pl-0">
        <span className="font-mono text-[11px] tracking-[.08em] text-muted2">止盈止损</span>
        {(
          [
            ["all", "全部"],
            ["flagged", "触及/接近 stop"],
            ["unset", "未设"],
          ] as const
        ).map(([k, label]) => (
          <Link key={k} href={href(params, { guard: k })} className={chip(guard === k)}>
            {label}
          </Link>
        ))}
      </div>

      <div className="ml-auto flex items-center gap-2.5">
        {isFiltered && (
          <Link href="/positions" className="h-7 rounded-lg px-2.5 text-[12.5px] font-medium text-brand">
            清除筛选
          </Link>
        )}
        <span className="font-mono text-xs text-muted">
          {shown} / {total}
        </span>
      </div>
    </div>
  );
}

import Link from "next/link";

import type { Position } from "@/lib/api";
import { accountMoney, accountRing, groupByAccount } from "../accounts/money";
import { BUCKET_LABELS } from "../buckets/summary";
import { NO_VALUE, money, pct } from "../format";
import { REST_COLOR, REST_KEY, ringSegments } from "../palette";
import { Ring } from "../Ring";

/**
 * Where the money sits, as a ring plus a legend.
 *
 * Server-rendered SVG, no chart library and no client boundary. The arcs are
 * constants once the shares are computed; nothing here needs a browser. The
 * cost of a library would be this repo's first runtime dependency and its
 * second client boundary, bought for a hover tooltip -- and the owner's
 * next chart is candlesticks, which needs a different library anyway.
 *
 * Because there IS no tooltip, the legend prints the money and the share as
 * text. That is not redundancy with the ring; it is the only place those
 * numbers exist.
 */

export interface Slice {
  key: string;
  label: string;
  value: number;
  /** Share of the ring's denominator.
   *
   * Named `share`, NOT `pct`. `AccountMoney.pct` in this codebase means the
   * UNREALISED PERCENTAGE, and this row shows both numbers side by side --
   * one field name carrying two meanings is how a wrong number reads as a
   * right one. */
  share: number;
  /** Unrealised percentage against this group's own cost. Null when the
   *  cost is zero: 0/0 is not 0%. */
  gain: number | null;
  /** Positions in this group, priced or not. */
  count: number;
  /** False when nothing in this group has a quote. Such a group gets a ROW
   *  (it is a real account holding real shares) but no ARC -- the ring is
   *  built from priced value, and an arc of zero would claim it is empty. */
  priced: boolean;
  color: string;
  href: string;
  /** Unfiled money. Carries the warn palette across the whole row, not just
   * the dot -- a warn dot beside muted text reads as one more category. */
  warn?: boolean;
}

/** Which grouping the ring is showing. The two share one shape and one
 * denominator; only the grouping and the links differ. */
export type DistMode = "account" | "bucket";

function accountSlices(positions: Position[]): Slice[] {
  const money = groupByAccount(positions);
  const total = [...money.values()].reduce((a, m) => a + (m.value ?? 0), 0);

  // One palette, shared with the accounts page, looked up by account name.
  // Both surfaces order by priced value here, so an index would agree by
  // accident with four accounts and disagree past seven, where this side
  // would wrap around the palette and the other would fold a remainder.
  const ring = accountRing(positions);

  return [...money.entries()]
    // Priced value descending, and an account with nothing priced sorts
    // last rather than as zero -- it is not zero, it is unknown.
    .sort((a, b) => (b[1].value ?? -1) - (a[1].value ?? -1))
    .map(([name, m]) => ({
      key: name,
      label: name,
      value: m.value ?? 0,
      share: total === 0 || m.value === null ? 0 : (m.value / total) * 100,
      gain: m.pct,
      count: m.count,
      priced: m.value !== null,
      color: ring.colorOf(name),
      href: `/accounts?account=${encodeURIComponent(name)}`,
    }));
}

/** The slug an unfiled position is grouped under here. Not a bucket -- the
 * seven are a closed set, and an eighth key would quietly become one. */
const UNCLASSIFIED = "__unclassified__";

function bucketSlices(positions: Position[]): Slice[] {
  // Grouped over EVERY position, not the priced ones, so a bucket whose
  // holdings are all unpriced still gets a row -- the same treatment the
  // account tab gives such an account. Deriving the rows from priced totals
  // made the two tabs behave differently in the one case that matters.
  const groups = new Map<string, Position[]>();
  for (const p of positions) {
    const key = p.bucket ?? UNCLASSIFIED;
    const group = groups.get(key);
    if (group) group.push(p);
    else groups.set(key, [p]);
  }

  const money = new Map([...groups].map(([k, ps]) => [k, accountMoney(ps)]));
  const total = [...money.values()].reduce((a, m) => a + (m.value ?? 0), 0);
  const share = (v: number | null) => (total === 0 || v === null ? 0 : (v / total) * 100);

  // Filed buckets only. Unclassified takes the warn palette below rather
  // than a categorical colour, so letting it into the ring would consume a
  // colour nothing wears.
  const ring = ringSegments(
    Object.keys(BUCKET_LABELS)
      .filter((slug) => (money.get(slug)?.value ?? null) !== null)
      .map((slug) => ({ key: slug, value: money.get(slug)!.value as number })),
  );

  const row = (key: string, label: string): Slice => {
    const m = money.get(key)!;
    return {
      key,
      label,
      value: m.value ?? 0,
      share: share(m.value),
      gain: m.pct,
      count: m.count,
      priced: m.value !== null,
      color: ring.colorOf(key),
      href: `/buckets?bucket=${encodeURIComponent(key)}`,
    };
  };

  const filed = Object.keys(BUCKET_LABELS)
    .filter((slug) => money.has(slug))
    .sort((a, b) => (money.get(b)!.value ?? -1) - (money.get(a)!.value ?? -1))
    .map((slug) => row(slug, BUCKET_LABELS[slug] ?? slug));

  if (!money.has(UNCLASSIFIED)) return filed;

  const unfiled = money.get(UNCLASSIFIED)!;
  return [
    ...filed,
    {
      ...row(UNCLASSIFIED, `${unfiled.count} 个未分类`),
      // The warn palette, not a categorical colour: unfiled is not an eighth
      // category, it is the part nobody has answered for.
      color: "var(--color-warn-bd)",
      href: "/positions?bucket=none",
      warn: true,
    },
  ];
}

/** The overview's ring: the shared component, fed this tab's slices.
 *
 * Only priced groups get an arc. A group with nothing quoted has no share
 * of a denominator built from priced value.
 *
 * The arcs here are links -- this ring sits beside a legend that navigates,
 * and a ring that does nothing next to it reads as decoration. The four
 * rings added beside the accounts and buckets tables have no links, which
 * is why the shared component treats `href` as optional rather than
 * assuming one.
 */
function OverviewRing({ slices, total }: { slices: Slice[]; total: number }) {
  // Only priced groups get an arc. A group with nothing quoted has no share
  // of a denominator built from priced value.
  const drawn = slices.filter((s) => s.priced);
  const folded = drawn.filter((s) => s.color === REST_COLOR);

  return (
    <Ring
      segments={[
        ...drawn
          .filter((s) => s.color !== REST_COLOR)
          .map((s) => ({
            key: s.key,
            label: s.label,
            share: s.share,
            color: s.color,
            href: s.href,
          })),
        // The tail past the palette, as ONE arc. The rows stay listed
        // individually in the legend beside it, each with the neutral dot:
        // they do have an arc, they share it. Drawing them separately would
        // repeat colours, and with the legend's dots as the correspondence
        // a repeat is not a cosmetic problem.
        ...(folded.length
          ? [
              {
                key: REST_KEY,
                label: `其他 ${folded.length} 个`,
                share: folded.reduce((sum, s) => sum + s.share, 0),
                color: REST_COLOR,
              },
            ]
          : []),
      ]}
      size={190}
      centerLabel="总市值"
      centerValue={money(total)}
      className="max-md:h-[150px] max-md:w-[150px]"
    />
  );
}

/** The two tabs.
 *
 * `dist` is a key of its own on purpose. `account` and `acct` collided once
 * in this console -- one selected a position, the other filtered the table,
 * both sides had passing tests, and the bug was only visible by clicking in
 * a real browser. Reusing `bucket` here would repeat it against the buckets
 * page's own selection param.
 */
function Tabs({ mode, positions }: { mode: DistMode; positions: Position[] }) {
  const accounts = new Set(positions.map((p) => p.account)).size;
  const buckets = new Set(
    positions.map((p) => p.bucket).filter((b): b is string => b !== null),
  ).size;

  const cls = (on: boolean) =>
    "px-3 py-1.5 text-[12px] " +
    (on ? "border-b-2 border-brand font-semibold text-ink" : "text-muted");

  return (
    <div className="mb-3 flex gap-1 border-b border-hair">
      <Link
        data-testid="tab-account"
        href="/"
        aria-current={mode === "account" ? "page" : undefined}
        className={cls(mode === "account")}
      >
        账户分布 <span className="text-muted2">{accounts}</span>
      </Link>
      <Link
        data-testid="tab-bucket"
        href="/?dist=bucket"
        aria-current={mode === "bucket" ? "page" : undefined}
        className={cls(mode === "bucket")}
      >
        桶分布 <span className="text-muted2">{buckets}</span>
      </Link>
    </div>
  );
}

export function Distribution({
  positions,
  mode = "account",
}: {
  positions: Position[];
  mode?: DistMode;
}) {
  const rows = mode === "bucket" ? bucketSlices(positions) : accountSlices(positions);
  const total = rows.reduce((a, b) => a + b.value, 0);

  return (
    <div className="rounded-[10px] border border-hair bg-surface p-4">
      <Tabs mode={mode} positions={positions} />
      <div className="flex items-center gap-5 max-md:flex-col max-md:items-stretch">
        <OverviewRing slices={rows} total={total} />
        <div className="min-w-0 flex-1">
          {rows.map((s) => (
            <Link
              key={s.key}
              data-testid={`row-${s.key}`}
              href={s.href}
              className={
                "block border-b border-hair2 py-2 last:border-b-0 hover:bg-hair/40 " +
                (s.warn ? "font-medium text-warn-fg" : "")
              }
            >
              <span className="flex items-baseline gap-2 text-[12.5px]">
                {/* No dot when there is no arc for it to point at. */}
                {s.priced ? (
                  <span
                    data-dot
                    className="size-2 flex-none rounded-full"
                    style={{ background: s.color }}
                  />
                ) : (
                  <span className="size-2 flex-none" />
                )}
                <span className="min-w-0 flex-1 truncate">{s.label}</span>
                <span className="font-mono tabular-nums">
                  {s.priced ? money(s.value) : NO_VALUE}
                </span>
                <span
                  data-share
                  className={
                    "w-14 text-right font-mono tabular-nums " +
                    (s.warn ? "" : "text-muted")
                  }
                >
                  {/* A dash, never 0%. Zero is a number the owner could act
                      on; "nobody has priced this" is not, and the two must
                      not look alike. */}
                  {s.priced ? `${s.share.toFixed(1)}%` : NO_VALUE}
                </span>
              </span>
              <span className="mt-1.5 flex items-center gap-2.5">
                <span className="h-[5px] flex-1 overflow-hidden rounded-full bg-hair2">
                  <span
                    data-bar
                    className="block h-[5px] rounded-full"
                    style={{ width: `${s.share}%`, background: s.color }}
                  />
                </span>
                {/* Unrealised percentage, NOT the share. The two sit on one
                    row now, and `pct` means the other one on AccountMoney. */}
                <span
                  data-gain
                  className={
                    "w-[70px] text-right font-mono text-[11px] " +
                    (s.gain === null
                      ? "text-muted2"
                      : s.gain >= 0
                        ? "text-gain"
                        : "text-loss")
                  }
                >
                  {s.gain === null ? NO_VALUE : pct(s.gain)}
                </span>
                <span className="font-mono text-[11px] text-muted2">
                  {s.count} 个持仓
                </span>
              </span>
            </Link>
          ))}
        </div>
      </div>
      {/* Each surface states its own denominator. The buckets table's share
          column divides by the SEVEN; this ring divides by every account.
          Unclassified therefore has a share here and none there -- two
          answers to two questions, and the only thing that keeps them from
          reading as a contradiction is both saying which question they
          answered. No JSX line break inside a sentence: a newline between
          two Chinese clauses renders as a stray space. */}
      <div data-testid="denominator" className="mt-3 text-[11.5px] text-muted2">
        {mode === "bucket" ? (
          <>
            占比的分母是<b className="font-semibold">全部账户的已定价市值</b>（{money(total)}）。桶页表格里那一列的分母是<b className="font-semibold">七桶</b>，是另一个问题。
          </>
        ) : (
          <>
            占比的分母是<b className="font-semibold">全部账户的已定价市值</b>（{money(total)}）。缺报价的持仓不进分子也不进分母。
          </>
        )}
      </div>
    </div>
  );
}

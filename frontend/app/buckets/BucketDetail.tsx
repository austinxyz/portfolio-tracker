import { money, signed, NO_VALUE } from "../format";
import type { Position } from "@/lib/api";
import { BUCKET_LABELS } from "./summary";
import { REST_KEY, ringSegments } from "../palette";
import { Ring } from "../Ring";

/**
 * One bucket, opened: its holdings and how they split across accounts.
 *
 * The account split is the reason this page exists. `KWEB` and `MCHI` sit
 * in two Roth accounts, and the accounts view can never answer "how much
 * is in China" -- it groups by the other dimension.
 *
 * The same ticker appears once per account. Collapsing them would hide
 * exactly the spread this view was built to show.
 */
export function BucketDetail({
  bucket,
  positions,
}: {
  bucket: string;
  positions: Position[];
}) {
  const held = positions.filter((p) => p.bucket === bucket);
  const total = held.reduce((sum, p) => sum + (p.market_value ?? 0), 0);

  const byAccount = new Map<string, number>();
  for (const p of held) {
    byAccount.set(p.account, (byAccount.get(p.account) ?? 0) + (p.market_value ?? 0));
  }
  const accounts = [...byAccount.entries()].sort((a, b) => b[1] - a[1]);

  // Split by account, over THIS BUCKET's value. On the buckets page that
  // is the third denominator on one screen, after the table's seven-bucket
  // share column and the ring beneath it, so it says so below.
  const ring = ringSegments(accounts.map(([key, value]) => ({ key, value })));
  const rest = ring.segments.find((s) => s.key === REST_KEY);

  return (
    <aside className="h-full overflow-auto border-l border-hair bg-surface2 p-4">
      <div className="text-[15px] font-semibold text-ink">
        {BUCKET_LABELS[bucket] ?? bucket}{" "}
        <span className="font-mono text-[11px] font-normal text-muted2">{bucket}</span>
      </div>
      <div className="mt-0.5 font-mono text-[13px] tabular-nums text-muted">
        {money(total)} · {held.length} 个持仓
      </div>

      <div className="mt-4 text-[11px] font-medium tracking-[.09em] text-muted">
        跨账户分布
      </div>
      {total > 0 && (
        <div data-ring="bucket-accounts" className="mt-3 flex flex-col items-center gap-3">
          <Ring
            segments={ring.segments.map((s) => ({
              key: s.key,
              label: s.key === REST_KEY ? `其他 ${s.count} 个` : s.key,
              share: (s.value / total) * 100,
              color: s.color,
            }))}
            size={196}
            centerLabel="桶市值"
            centerValue={money(total)}
          />
          {/* No JSX line break inside a sentence: a newline between two
              Chinese clauses renders as a stray space. */}
          <div data-ring-denominator className="w-full text-[11.5px] text-muted">
            {rest && (
              <>环上末段是<b className="font-semibold text-ink">其他 {rest.count} 个</b>（{money(rest.value)}），下面仍逐行列出。</>
            )}
            占比的分母是<b className="font-semibold text-ink">这个桶的市值</b>（{money(total)}），与上表那一列的分母不同。
          </div>
        </div>
      )}
      <div className="mt-2 flex flex-col gap-1 text-[12px] text-muted">
        {accounts.map(([name, value]) => (
          <span key={name} data-account-share={name} className="flex items-center gap-2.5">
            {/* The dot is the legend; the ring above carries none. A folded
                account shares the neutral arc and keeps a dot for it. */}
            <span
              data-dot
              className="size-[9px] flex-none rounded-[3px]"
              style={{ background: ring.colorOf(name) }}
            />
            <span className="min-w-0 truncate">
              {name} · {money(value)} ·{" "}
              {total ? ((value / total) * 100).toFixed(0) : 0}%
            </span>
          </span>
        ))}
      </div>

      <div className="mt-4 text-[11px] font-medium tracking-[.09em] text-muted">
        桶内持仓
      </div>
      <table className="mt-2 w-full border-separate border-spacing-0">
        <tbody>
          {held.map((p) => (
            <tr key={`${p.ticker}-${p.account}`}>
              <td className="border-b border-hair2 py-2 text-[13px] font-medium">
                {p.ticker}
                <div className="text-[11.5px] font-normal text-muted">{p.account}</div>
              </td>
              <td className="border-b border-hair2 py-2 text-right font-mono text-[13px] tabular-nums">
                {p.market_value === null ? NO_VALUE : money(p.market_value)}
                <div
                  className={
                    "text-[11.5px] " +
                    (p.unrealized_pnl === null
                      ? "text-muted"
                      : p.unrealized_pnl >= 0
                        ? "text-gain"
                        : "text-loss")
                  }
                >
                  {p.unrealized_pnl === null ? NO_VALUE : signed(p.unrealized_pnl)}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </aside>
  );
}

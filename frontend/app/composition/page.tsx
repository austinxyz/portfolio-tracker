import { fetchAccounts, fetchComposition, fetchPositions } from "@/lib/api";
import { ConsoleShell } from "../ConsoleShell";
import { quoteStamp } from "../quote";
import { accountRing } from "../accounts/money";
import { BUCKET_LABELS } from "../buckets/summary";
import { UNCLASSIFIED } from "./labels";
import { REST_COLOR } from "../palette";
import { CATEGORICAL } from "../tokens";
import { compositionHref, readComposition, resolveDay } from "./query";
import { DayForm } from "./DayForm";
import { DayCompare } from "./DayCompare";
import { CompositionView } from "./CompositionView";
import { Switch } from "./Switch";

/**
 * Where the money is spread, day by day.
 *
 * `force-dynamic`, and deliberately NO `revalidate`. A revalidate value
 * makes Next pre-render this route at build time and the server-side fetch
 * below really goes out during the build, so a deploy would fail whenever
 * the backend happened to be asleep.
 *
 * The three fetches run together: on a cold Render instance they queue
 * behind one wake-up rather than each paying for their own.
 */

export const dynamic = "force-dynamic";

export default async function CompositionPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const view = readComposition(await searchParams);

  const [data, accounts, positions] = await Promise.all([
    fetchComposition(view.dim),
    fetchAccounts(),
    fetchPositions(),
  ]);

  // POSITIONS, not this page's own series. `ringSegments` assigns colour by
  // RANK, so a candidate set built from the layers here -- which omits any
  // account whose holdings were never priced -- would rank differently and
  // hand an account a colour the accounts page does not give it. That
  // exact defect has shipped in this repository.
  const { colorOf } = accountRing(positions);

  // Resolved against the SERIES, not the calendar: only trading days
  // with quotes exist here, and a date field cannot refuse the rest.
  const chosen = resolveDay(
    data.points.map((point) => point.day),
    view.day,
  );

  const colorFor = (group: string) =>
    view.dim === "account" ? colorOf(group) : bucketColor(group, data.groups);

  const labelOf = (group: string) =>
    view.dim === "account"
      ? group
      : group === UNCLASSIFIED
        ? "未分类"
        : (BUCKET_LABELS[group] ?? group);

  return (
    <ConsoleShell
      active="composition"
      positionCount={positions.length}
      accountCount={accounts.length}
      stamp={quoteStamp(positions)}
      title="构成"
      count={`${data.points.length} 个交易日`}
      subtitle="钱挪到哪里去了。层高是市值，与涨跌解耦。"
    >
      <div>
        <div className="mb-4 flex flex-wrap items-center gap-x-[18px] gap-y-2.5">
          <DayForm view={view} />
          <Switch
            label="切分"
            options={[
              { value: "bucket", label: "桶", href: compositionHref(view, { dim: "bucket" }) },
              { value: "account", label: "账户", href: compositionHref(view, { dim: "account" }) },
            ]}
            current={view.dim}
          />
          <Switch
            label="纵轴"
            options={[
              { value: "share", label: "占比", href: compositionHref(view, { axis: "share" }) },
              { value: "abs", label: "绝对额", href: compositionHref(view, { axis: "abs" }) },
            ]}
            current={view.axis}
          />
        </div>

        <CompositionView
          data={data}
          dim={view.dim}
          axis={view.axis}
          markIndex={chosen?.index ?? null}
          colorOf={colorFor}
          labelOf={labelOf}
        />

        {chosen && (
          <div className="mt-6 border-t border-hair pt-5">
            {/* The right side is always the newest point -- it has no
                asked-for date and nothing to snap. Only the left goes
                through resolveDay. */}
            <DayCompare
              dayA={chosen.day}
              dayB={data.points[data.points.length - 1].day}
              asked={chosen.asked}
              groups={data.groups}
              valuesA={data.points[chosen.index].groups}
              valuesB={data.points[data.points.length - 1].groups}
              colorOf={colorFor}
              restColor={REST_COLOR}
              labelOf={labelOf}
            />
          </div>
        )}
      </div>
    </ConsoleShell>
  );
}

/** Buckets get the categorical palette in layer order, and unclassified
 *  gets the neutral one -- it is not a category, and an eighth hue would
 *  read as one.
 *
 *  Real values out of the token module, NOT `var(--color-cat${rank + 1})`.
 *  Tailwind keeps a theme variable only when something it can scan mentions
 *  it, and a name assembled at runtime is not scannable: `--color-cat1`
 *  survived on the strength of `text-cat1` elsewhere, cat2 through cat7 were
 *  dropped from the production CSS, and every band and arc past the first
 *  rendered with no colour. Dev builds emit everything, so this was invisible
 *  locally and to every rendering test. `accountRing` has always handed back
 *  real values; this is the same mechanism, not a second one. */
function bucketColor(group: string, groups: string[]): string {
  if (group === UNCLASSIFIED) return REST_COLOR;
  const rank = groups.filter((g) => g !== UNCLASSIFIED).indexOf(group);
  return rank >= 0 && rank < CATEGORICAL.length ? CATEGORICAL[rank] : REST_COLOR;
}

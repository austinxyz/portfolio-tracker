import { money } from "../format";
import { compareRows, type CompareRow } from "./compare";
import { DayRing } from "./DayRing";

/**
 * Two days side by side: a ring each, and one table describing both.
 *
 * The rings are not the answer on their own. The eye cannot compare arc
 * lengths across two circles -- 54.1% and 49.2% draw almost identically --
 * so the column that says what changed is the one holding the difference in
 * points. The rings say roughly what shape; the column says how much.
 *
 * There is no difference-in-money column, and that is deliberate. A per-group
 * change in dollars mixes price moves with buying and selling, and this page
 * exists on the premise that layer height is market value decoupled from
 * returns. Both amounts sit side by side; the reader who wants that
 * subtraction can do it, and the page does not do it for them.
 */

const DASH = "—";

const amount = (v: number | null) => (v === null ? DASH : money(v));
const share = (v: number | null) => (v === null ? DASH : `${v.toFixed(1)}%`);

/** Signed, and unsigned at zero. A leading `+` on nothing reads as a change. */
const points = (v: number | null) =>
  v === null ? DASH : `${v > 0 ? "+" : ""}${v.toFixed(1)}`;

const COLS = [
  { id: "amount-a", of: (r: CompareRow) => amount(r.a) },
  { id: "share-a", of: (r: CompareRow) => share(r.shareA) },
  { id: "amount-b", of: (r: CompareRow) => amount(r.b) },
  { id: "share-b", of: (r: CompareRow) => share(r.shareB) },
  { id: "delta", of: (r: CompareRow) => points(r.delta) },
] as const;

function Swatch({ color }: { color: string }) {
  return (
    <span
      aria-hidden
      className="mr-[7px] inline-block h-[9px] w-[9px] rounded-[2px] align-middle"
      style={{ background: color }}
    />
  );
}

/**
 * The wide layout: one row per group, six columns.
 *
 * Both layouts render from the SAME rows, and both are in the DOM with CSS
 * choosing one. That puts two copies of every figure on the page, which is
 * why the parity test is not optional -- it is what this choice costs.
 */
function Wide({ rows, dayA, dayB }: { rows: CompareRow[]; dayA: string; dayB: string }) {
  return (
    <table
      data-testid="compare-wide"
      className="hidden border-collapse text-[13px] md:table"
    >
      <thead>
        <tr className="text-muted2">
          <th className="border-b border-hair pb-1.5 text-left font-semibold">组</th>
          {[`金额 ${dayA}`, "占比", `金额 ${dayB}`, "占比", "Δpt"].map((h, i) => (
            <th
              key={i}
              className="whitespace-nowrap border-b border-hair pb-1.5 pl-4 text-right font-semibold"
            >
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} data-testid={`row-${r.key}`}>
            <td className="whitespace-nowrap py-[3px]">
              <Swatch color={r.color} />
              {r.label}
            </td>
            {COLS.map((c) => (
              <td
                key={c.id}
                data-testid={c.id}
                className="whitespace-nowrap py-[3px] pl-4 text-right font-mono tabular-nums"
              >
                {c.of(r)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The narrow layout: two rows per group, so six columns fit 390px without
 *  scrolling. Same rows, same formatters -- only the arrangement differs. */
function Narrow({ rows, dayA, dayB }: { rows: CompareRow[]; dayA: string; dayB: string }) {
  return (
    <table data-testid="compare-narrow" className="w-full border-collapse text-[12.5px] md:hidden">
      {/* One <tbody> PER GROUP, siblings -- not nested inside an outer one.
          A table may hold several tbody elements; a tbody may not hold
          another. The nested form parses differently in a browser than the
          server rendered it, so React tore the tree down and rebuilt it on
          every load. jsdom tolerates the nesting, so 802 unit tests were
          green, and the e2e suite passed 28 of 28 -- the only trace was a
          hydration error in the dev server's log. */}
      {rows.map((r) => (
        <tbody key={r.key} data-testid={`row-${r.key}`}>
            <tr>
              {/* NOT whitespace-nowrap. A real account name --
                  "Spouse Roth IRA (Fidelity)" -- plus three numeric
                  columns cannot fit 390px on one line, and forcing it wide
                  pushes the PAGE into horizontal scroll. The table itself
                  reported no overflow while doing it, which is why the
                  measurement has to be taken on the document. */}
              <td rowSpan={2} className="border-t border-hair py-1 pr-2.5 align-top">
                <Swatch color={r.color} />
                {r.label}
              </td>
              <td className="whitespace-nowrap border-t border-hair pt-1 text-muted2">{dayA}</td>
              <td
                data-testid="amount-a"
                className="border-t border-hair pt-1 pl-2.5 text-right font-mono tabular-nums"
              >
                {amount(r.a)}
              </td>
              <td
                data-testid="share-a"
                className="border-t border-hair pt-1 pl-2.5 text-right font-mono tabular-nums text-muted2"
              >
                {share(r.shareA)}
              </td>
            </tr>
            <tr>
              <td className="whitespace-nowrap pb-1 text-muted2">{dayB}</td>
              <td
                data-testid="amount-b"
                className="pb-1 pl-2.5 text-right font-mono tabular-nums"
              >
                {amount(r.b)}
              </td>
              <td
                data-testid="share-b"
                className="pb-1 pl-2.5 text-right font-mono tabular-nums text-muted2"
              >
                {share(r.shareB)}
              </td>
              <td data-testid="delta" className="pb-1 pl-2.5 text-right font-mono tabular-nums">
                {points(r.delta)}
              </td>
          </tr>
        </tbody>
      ))}
    </table>
  );
}

export function DayCompare({
  dayA,
  dayB,
  asked,
  groups,
  valuesA,
  valuesB,
  colorOf,
  restColor,
  labelOf,
}: {
  dayA: string;
  dayB: string;
  /** What the URL asked for, when the selected day was snapped. */
  asked: string | null;
  groups: string[];
  valuesA: Record<string, number>;
  valuesB: Record<string, number>;
  colorOf: (group: string) => string;
  restColor: string;
  labelOf: (group: string) => string;
}) {
  const { rows, totalA, totalB } = compareRows({
    groups,
    a: valuesA,
    b: valuesB,
    colorOf,
    restColor,
    labelOf,
  });

  const segments = (pick: (r: CompareRow) => number | null, total: number) =>
    rows
      .filter((r) => pick(r) !== null)
      .map((r) => ({
        key: r.key,
        label: r.label,
        share: total > 0 ? ((pick(r) as number) / total) * 100 : 0,
        color: r.color,
      }));

  // The dates, not the figures. Two days whose composition happens to match
  // exactly is a real fact worth seeing; only the same date is degenerate.
  const sameDay = dayA === dayB;

  return (
    <div>
      {sameDay ? (
        <p data-testid="same-day" className="mb-3 text-xs text-muted2">
          <strong className="text-ink">两侧是同一天</strong>（{dayB}）—— 选定日就是最新报价日，
          所以 Δpt 全为 0.0。选另一天来比较。
        </p>
      ) : (
        <p className="mb-3 text-xs text-muted2">
          {dayA} → <strong className="text-ink">{dayB}</strong>（最新报价日，不是当日），
          组合总额 {money(totalA)} → {money(totalB)}。
        </p>
      )}

      <div className="flex flex-wrap items-start gap-x-[34px] gap-y-4 max-md:flex-col max-md:items-stretch">
        <DayRing side="a" day={dayA} caption="选定日" total={totalA} segments={segments((r) => r.a, totalA)} />
        <DayRing side="b" day={dayB} caption="最新报价日" total={totalB} segments={segments((r) => r.b, totalB)} />
        <div className="min-w-0">
          <Wide rows={rows} dayA={dayA} dayB={dayB} />
          <Narrow rows={rows} dayA={dayA} dayB={dayB} />
        </div>
      </div>

      {asked !== null && (
        <p className="mt-3 text-xs text-muted2" data-testid="day-snapped">
          {asked} 没有报价，显示的是 <strong className="text-ink">{dayA}</strong>
          （不晚于所选日期的最后一个交易日）
        </p>
      )}
    </div>
  );
}

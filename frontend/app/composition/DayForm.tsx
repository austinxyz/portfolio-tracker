import {
  AXIS_KEY,
  COMPOSITION_PATH,
  DAY_KEY,
  DIM_KEY,
  type CompositionView,
} from "./query";

/**
 * Pick a day. A GET form, because this page is a Server Component and every
 * control on it writes the URL rather than component state.
 *
 * A plain text field rather than <input type="date">: the native picker
 * differs a lot between browsers, and -- more to the point -- it offers
 * every date in the calendar while only trading days with quotes exist
 * here. Neither control can refuse a bad date, so the page snaps and says
 * so; the text field at least does not imply it validated anything. The
 * trades page uses the same shape for the same reason.
 */

/**
 * The keys this form must not drop.
 *
 * ONE component rather than a hidden input per form. A form rewrites the
 * whole query string from its own fields, so anything without an input
 * here is silently dropped -- and the last time the exits were enumerated
 * by hand, the one with missing conditions was the date form, while the
 * tests for the other two exits stayed green. One implementation is the fix
 * for that class of bug; a tidier list is not.
 *
 * `day` is deliberately absent: it is the field the form exists to change.
 */
export function CarriedFields({ view }: { view: CompositionView }) {
  return (
    <>
      <input type="hidden" name={DIM_KEY} value={view.dim} />
      <input type="hidden" name={AXIS_KEY} value={view.axis} />
    </>
  );
}

export function DayForm({ view }: { view: CompositionView }) {
  return (
    <form action={COMPOSITION_PATH} className="flex flex-wrap items-center gap-2">
      <CarriedFields view={view} />
      <label htmlFor="composition-day" className="text-[13px] text-muted2">
        日期
      </label>
      <input
        id="composition-day"
        name={DAY_KEY}
        defaultValue={view.day ?? ""}
        placeholder="YYYY-MM-DD"
        inputMode="numeric"
        className="w-[130px] rounded-md border border-hair px-[9px] py-[5px] text-[13px]"
      />
      <button
        type="submit"
        className="cursor-pointer rounded-md border border-hair bg-surface px-[13px] py-[5px] text-[13px]"
      >
        看这天
      </button>
    </form>
  );
}

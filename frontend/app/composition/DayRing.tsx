import { Ring, type RingSegment } from "../Ring";
import { money } from "../format";

/**
 * One day, as a ring. Nothing else.
 *
 * The legend used to live here. It cannot any more: the page now draws two
 * of these and describes both with ONE table, so the figures belong to
 * neither ring. What is left is the drawing, its centre, and a caption
 * saying which day this is.
 *
 * The ring's AREA does not encode the total -- two days draw the same size
 * however far apart their totals are -- so the money is written in the
 * centre rather than implied by the size.
 */
export function DayRing({
  side,
  day,
  caption,
  total,
  segments,
  size = 165,
}: {
  /** Which of the pair this is. Named explicitly rather than inferred from
   *  the caption: deriving an identifier from display text couples the two,
   *  and the caption is the half that gets reworded. */
  side: "a" | "b";
  day: string;
  /** Which of the two this is, in words. */
  caption: string;
  total: number;
  segments: RingSegment[];
  size?: number;
}) {
  return (
    <div data-ring className="text-center">
      <Ring
        segments={segments}
        size={size}
        centerLabel={money(total)}
        centerValue={day}
        className="mx-auto max-md:h-[140px] max-md:w-[140px]"
        ariaLabel={`${day} 的构成`}
      />
      <p className="mt-1 text-[11px] text-muted2">{caption}</p>
      <p className="sr-only" data-testid={`day-${side}`}>
        {day}
      </p>
      <p className="sr-only" data-testid={`total-${side}`}>
        {money(total)}
      </p>
    </div>
  );
}

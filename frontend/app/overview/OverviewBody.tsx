import type { Position } from "@/lib/api";
import { guardOf, isAlerting } from "../guard";
import { Alerts } from "./Alerts";
import { Distribution, type DistMode } from "./Distribution";

/**
 * The distribution card, and the alerts beside it when there are any.
 *
 * Two shapes, not one. `Alerts` renders nothing at all when nothing is
 * flagged -- a deliberate existing choice, because an empty panel reads as
 * broken rather than as good news. Most days here are quiet, so a fixed
 * two-column grid would spend most of its life with a wide strip of nothing
 * beside the card.
 *
 * So the second track is only laid out when something will occupy it. The
 * decision is made HERE rather than inside Alerts, because a grid has to
 * know its columns before its children render.
 *
 * Going full width changes the WIDTH only: the ring keeps its size, and the
 * list stretches. A ring that grew on quiet days would make one page look
 * like two designs.
 *
 * Extracted from the page so both shapes are testable -- the page itself is
 * an async server component and cannot be rendered in a test.
 */
export function OverviewBody({
  positions,
  mode,
}: {
  positions: Position[];
  mode: DistMode;
}) {
  // The same predicate Alerts filters by. Asking it here rather than
  // rendering Alerts and checking for null keeps one definition of "is
  // there anything to report".
  const alerting = positions.some((p) => isAlerting(guardOf(p)));

  return (
    <div
      data-testid="overview-body"
      data-columns={alerting ? "2" : "1"}
      className={
        "grid items-start gap-[18px] max-md:grid-cols-1 " +
        (alerting ? "grid-cols-[1.5fr_1fr]" : "grid-cols-1")
      }
    >
      <Distribution positions={positions} mode={mode} />
      {alerting && <Alerts positions={positions} />}
    </div>
  );
}

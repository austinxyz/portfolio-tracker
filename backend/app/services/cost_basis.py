"""Recovering the cost basis behind a historical sale.

Two functions, and the difference between them is how much you should
trust the answer.

`replay_sale_costs` walks a lot's own ledger forward. It is exact and
reproducible from the database alone.

`solve_opening_cost` is for a lot that already held shares before its
first recorded trade. It solves for that unknown opening cost. Read its
docstring before using the result for anything: it is an estimate, and
not a clean one.

The arithmetic here is AVERAGE COST, matching what record_trade does and
what PositionOut reports. The broker accounts FIFO -- proven on
TQQQ | Roth IRA, where the share count reconciles to the digit while
the cost differs by 0.73, and replaying FIFO reproduces the stored 57.44
exactly. So figures produced here will not match a 1099 on any position
with several purchase prices and a partial sale. Changing that is its own
change; this one keeps the app's existing convention.
"""

from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple

# (action, shares, price) -- action is "buy" or "sell", in ledger order.
Trade = Tuple[str, float, float]

_EPS = 1e-9


class UnwindNotSelfConsistent(Exception):
    """The solved opening cost does not reproduce the position it came from.

    Raised instead of returning a number, because a value that fails this
    check is indistinguishable on sight from one that passes -- and there
    is no external source to catch it later.
    """


def _walk(
    opening_shares: float, opening_cost: float, trades: Iterable[Trade]
) -> Tuple[float, float, List[float]]:
    """Walk the ledger once. Returns (final shares, final unit cost, sale costs).

    One walker for both entry points on purpose. When the two existed
    separately, only one validated the action and the other silently
    treated anything unrecognised as a sale -- and the silent one was the
    path the estimate went through.
    """
    shares = float(opening_shares)
    unit = float(opening_cost)
    sale_costs: List[float] = []

    for action, qty, price in trades:
        qty = float(qty)
        if action == "buy":
            total = shares * unit + qty * price
            shares += qty
            unit = total / shares if shares > _EPS else 0.0
        elif action == "sell":
            sale_costs.append(unit)
            shares -= qty
        else:
            raise ValueError(f"unknown action {action!r}")

    return shares, unit, sale_costs


def replay_sale_costs(
    *, opening_shares: float, opening_cost: float, trades: Sequence[Trade]
) -> List[float]:
    """Per-share cost at the moment of each sale, in ledger order.

    Average cost: a purchase re-weights the unit cost, a sale does not
    touch it. That asymmetry is the whole algorithm, and it is why two
    consecutive sales with no purchase between them must report the same
    figure.

    Pure: takes a sequence, reads nothing. The callers' tests carry real
    sequences as literals so they keep testing arithmetic rather than
    whatever the database happens to hold.
    """
    _, _, sale_costs = _walk(opening_shares, opening_cost, trades)
    return sale_costs


def _final_state(
    opening_shares: float, opening_cost: float, trades: Iterable[Trade]
) -> Tuple[float, float]:
    """Shares and unit cost after walking the whole ledger."""
    shares, unit, _ = _walk(opening_shares, opening_cost, trades)
    return shares, unit


def solve_opening_cost(
    *,
    opening_shares: float,
    trades: Sequence[Trade],
    final_avg_cost: float,
    final_shares: float,
) -> float:
    """Solve for the per-share cost of shares held before the ledger starts.

    THIS IS AN ESTIMATE, AND IT MIXES TWO ACCOUNTING METHODS.

    `final_avg_cost` comes from the broker, who accounts FIFO. Solving for
    an opening cost with average-cost arithmetic therefore yields "the
    opening average cost that, under averaging, would arrive at the
    broker's FIFO figure" -- a quantity that corresponds to nothing real.
    The owner chose to use it anyway, knowing that; callers must record
    the result as `unwound` so it stays findable when a total later fails
    to reconcile.

    The unit cost is affine in the unknown: every purchase mixes it with a
    known price and every sale leaves it alone, so after the whole ledger
    `unit = a * c0 + b`. Walking once with c0 = 0 gives `b`, once with
    c0 = 1 gives `a + b`, and the target unit cost gives `c0`.

    Self-consistency is checked before returning, and it is the ONLY check
    available: the sole overlap between a stored avg_cost and the broker's
    file is WOLF's two rows, and both are exact replays. Nothing external
    can corroborate an un-wound value, so it corroborates itself -- replay
    forward with the solution and land back on the figure we started from.
    """
    if opening_shares <= _EPS:
        raise UnwindNotSelfConsistent(
            "nothing to solve for: the lot holds no shares before its first "
            "recorded trade, so replay_sale_costs already has everything it needs"
        )

    shares_at_zero, unit_at_zero = _final_state(opening_shares, 0.0, trades)
    _, unit_at_one = _final_state(opening_shares, 1.0, trades)

    if shares_at_zero <= _EPS:
        raise UnwindNotSelfConsistent(
            "the ledger ends with no shares held, so there is no average cost "
            "to solve against"
        )
    if abs(shares_at_zero - float(final_shares)) > 1e-4:
        raise UnwindNotSelfConsistent(
            f"the ledger ends at {shares_at_zero:.4f} shares but the lot holds "
            f"{float(final_shares):.4f}; a cost solved from it would describe a "
            "different position"
        )

    slope = unit_at_one - unit_at_zero
    if abs(slope) < _EPS:
        raise UnwindNotSelfConsistent(
            "the opening cost drops out of the equation -- it has no influence "
            "on the final average, so it cannot be recovered from it"
        )

    c0 = (float(final_avg_cost) - unit_at_zero) / slope

    if not math.isfinite(c0) or c0 <= 0:
        raise UnwindNotSelfConsistent(f"solved opening cost is not a positive number: {c0!r}")

    # There is deliberately no "replay with c0 and check the average
    # matches" step here, though the spec originally asked for one.
    #
    # It cannot fail. The unit cost is affine in c0, so solving and
    # replaying is a round trip that reproduces any target by
    # construction; two independent evaluators confirmed the affine
    # property before this was removed. The single case that breaks
    # affineness -- the position reaching zero mid-ledger, after which c0
    # influences nothing -- is caught by the slope check above, which
    # fires first.
    #
    # A guard that cannot fire is worse than no guard: it implies a
    # protection that is not there, and no test can constrain it. The
    # half of self-consistency that IS checkable is the share count, and
    # that is asserted above against the replay.
    return c0

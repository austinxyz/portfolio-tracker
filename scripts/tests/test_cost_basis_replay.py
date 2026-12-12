"""Working out what a historical sale's cost basis was.

Three sources, three reliabilities:

  replayed  walk the lot's own ledger forward. Exact, and reproducible
            from this database alone.
  unwound   the lot held shares before its first recorded trade, so the
            starting cost is unknown. Solve for it. An ESTIMATE -- see
            the docstring on solve_opening_cost.
  imported  the broker's own figure, handled elsewhere.

Every sequence below is a literal copy of a real one. Deliberately not
read from the database: these test arithmetic, and reading live rows
would turn them red the next time either position is traded.
"""

import pytest

from cost_basis import (
    UnwindNotSelfConsistent,
    _final_state,
    replay_sale_costs,
    solve_opening_cost,
)


# TQQQ | Roth IRA, verbatim. No opening baseline: the lot is built
# entirely from these trades, so a forward replay needs nothing else.
TQQQ = [
    ("buy", 39.9990, 50.00),
    ("buy", 63.0670, 39.64),
    ("buy", 25.1160, 39.82),
    ("buy", 40.0000, 54.52),
    ("sell", 85.0000, 72.85),
    ("buy", 50.0000, 75.07),
]

# EBAY | ETRADE, verbatim. 3150 shares carried in from before the ledger
# starts, at an unknown cost. The first sale happens before any purchase,
# so its basis is that unknown opening cost and nothing else.
EBAY = [
    ("sell", 213.0, 89.42),
    ("buy", 51.0, 93.61),
    ("buy", 41.0, 93.61),
    ("buy", 31.0, 93.61),
    ("buy", 67.0, 93.61),
    ("sell", 94.0, 98.10),
    ("sell", 104.0, 96.19),
    ("sell", 100.0, 105.42),
    ("sell", 207.0, 112.58),
]


class TestReplay:
    def test_a_sale_after_later_purchases_predates_them(self):
        # 07-13 sells at the average of the four purchases before it. The
        # 07-15 purchase raises the lot's average afterwards, so today's
        # avg_cost (56.7074) is NOT this sale's basis.
        costs = replay_sale_costs(opening_shares=0, opening_cost=0, trades=TQQQ)
        assert costs == [pytest.approx(45.6698, abs=1e-4)]

    def test_selling_does_not_move_the_unit_cost(self):
        # Two sales, no purchase between them. Under average cost the
        # second must carry the same figure as the first; an implementation
        # that recomputed on every trade would drift.
        trades = [("buy", 10, 10.0), ("buy", 10, 20.0), ("sell", 2, 99.0), ("sell", 3, 99.0)]
        assert replay_sale_costs(opening_shares=0, opening_cost=0, trades=trades) == [
            pytest.approx(15.0),
            pytest.approx(15.0),
        ]

    def test_a_sale_with_no_purchase_after_it_matches_todays_average(self):
        # The class-A case: 8 of the 16 backfilled sales look like this,
        # and for them the replay must agree with the stored avg_cost.
        trades = [("buy", 10, 10.0), ("buy", 10, 20.0), ("sell", 5, 99.0)]
        costs = replay_sale_costs(opening_shares=0, opening_cost=0, trades=trades)
        assert costs == [pytest.approx(15.0)]

    def test_purchases_weight_by_share_count_not_by_count_of_purchases(self):
        # 1 share at 10 and 99 at 20 averages to 19.9, not to 15. A mean of
        # the prices would pass the equal-size cases above.
        trades = [("buy", 1, 10.0), ("buy", 99, 20.0), ("sell", 1, 99.0)]
        assert replay_sale_costs(opening_shares=0, opening_cost=0, trades=trades) == [
            pytest.approx(19.9)
        ]

    def test_an_opening_position_participates_in_the_average(self):
        trades = [("buy", 100, 30.0), ("sell", 1, 99.0)]
        assert replay_sale_costs(opening_shares=100, opening_cost=10.0, trades=trades) == [
            pytest.approx(20.0)
        ]


class TestUnwind:
    def test_solves_the_opening_cost_ebay_carried_in(self):
        c0 = solve_opening_cost(opening_shares=3150, trades=EBAY, final_avg_cost=65.00,
                                final_shares=2622)
        assert c0 == pytest.approx(63.1492, abs=1e-4)

    def test_the_first_sale_predates_every_purchase_so_it_pays_the_opening_cost(self):
        c0 = solve_opening_cost(opening_shares=3150, trades=EBAY, final_avg_cost=65.00,
                                final_shares=2622)
        costs = replay_sale_costs(opening_shares=3150, opening_cost=c0, trades=EBAY)
        assert costs[0] == pytest.approx(63.1492, abs=1e-4)

    def test_the_solution_reproduces_the_position_it_came_from(self):
        # Nothing external can corroborate an un-wound value: WOLF's two
        # rows are the sole overlap between a stored avg_cost and the
        # broker's file, and both are exact replays. So it corroborates
        # itself -- walk the ledger forward with the solution and land on
        # both the stored average AND the stored share count.
        c0 = solve_opening_cost(opening_shares=3150, trades=EBAY, final_avg_cost=65.00,
                                final_shares=2622)
        shares, unit = _final_state(3150, c0, EBAY)
        assert unit == pytest.approx(65.00, abs=1e-6)
        assert shares == pytest.approx(2622, abs=1e-4)

    def test_an_opening_cost_with_no_influence_is_refused(self):
        # Sell the entire opening position before buying again: from that
        # point on c0 cannot affect anything, so it cannot be recovered.
        # Returning the solution of a degenerate equation would give a
        # number indistinguishable from a real one.
        trades = [("sell", 100.0, 50.0), ("buy", 40.0, 20.0)]
        with pytest.raises(UnwindNotSelfConsistent, match="no influence"):
            solve_opening_cost(opening_shares=100, trades=trades, final_avg_cost=20.0,
                               final_shares=40)

    def test_a_final_share_count_that_does_not_reconcile_is_refused(self):
        # If the ledger cannot even reproduce the share count, the cost it
        # produces describes some other position. Refuse rather than return
        # a number that looks like the others.
        #
        # The message is asserted, not just the exception: several guards
        # in this function reject this same input, and without naming one
        # a probe can delete any single guard and the test stays green --
        # which is exactly what happened the first time it was written.
        with pytest.raises(UnwindNotSelfConsistent, match="describe a different position"):
            solve_opening_cost(opening_shares=3150, trades=EBAY, final_avg_cost=65.00,
                               final_shares=9999)

    def test_a_sequence_that_ends_with_no_shares_is_refused(self):
        # Nothing left to carry an average, so no equation to solve.
        with pytest.raises(UnwindNotSelfConsistent):
            solve_opening_cost(opening_shares=10, trades=[("sell", 10, 5.0)],
                               final_avg_cost=1.0, final_shares=0)

    def test_a_sequence_with_no_opening_position_is_refused(self):
        # With opening_shares = 0 the unknown drops out of the equation
        # entirely -- there is nothing to solve for, and a caller asking
        # for one has confused this with the replay case.
        with pytest.raises(UnwindNotSelfConsistent, match="nothing to solve for"):
            solve_opening_cost(opening_shares=0, trades=TQQQ, final_avg_cost=56.7074,
                               final_shares=133.182)

    def test_a_solved_cost_that_is_not_positive_is_refused(self):
        # A negative target average -- a decimal shift, a sign lost
        # upstream -- solves to a negative opening cost. The affine
        # equation is perfectly happy with it, and every other guard here
        # passes: the shares reconcile and the slope is non-zero. Only
        # this one stands between that and a cost basis below zero.
        with pytest.raises(UnwindNotSelfConsistent, match="not a positive number"):
            solve_opening_cost(opening_shares=100, trades=[("sell", 50.0, 10.0)],
                               final_avg_cost=-5.0, final_shares=50)

    def test_a_solved_cost_that_is_not_finite_is_refused(self):
        # The other half of the same condition. `nan <= 0` is False, so a
        # positivity check alone lets it through and it then propagates
        # silently through every figure computed downstream.
        with pytest.raises(UnwindNotSelfConsistent, match="not a positive number"):
            solve_opening_cost(opening_shares=100, trades=[("sell", 50.0, 10.0)],
                               final_avg_cost=float("nan"), final_shares=50)


def test_an_unrecognised_action_is_refused_on_both_paths():
    # The two walkers used to be separate code, and only one validated:
    # the other treated anything that was not "buy" as a sale. The silent
    # one was the path the un-wind estimate went through, so a typo would
    # have been absorbed exactly where the numbers are least verifiable.
    bad = [("buy", 10, 10.0), ("sel", 5, 20.0)]
    with pytest.raises(ValueError, match="unknown action"):
        replay_sale_costs(opening_shares=0, opening_cost=0, trades=bad)
    with pytest.raises(ValueError, match="unknown action"):
        solve_opening_cost(opening_shares=100, trades=bad, final_avg_cost=10.0,
                           final_shares=105)

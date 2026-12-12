"""What this year did, measured from the year-start mark.

A DIFFERENT QUESTION from the one the positions page answers. That one
measures against cost — what this holding has done since it was bought.
This one measures against the mark on the first day of the year. For a
position bought at 20, marked at 100 on Jan 1 and sold at 80, the first
says +60 a share and the second says −20, and both are right about their
own question.

WHERE THE BASIS COMES FROM, and this is the whole design:

    a lot with a baseline row   the year-start price per share
    a lot without one           it did not exist on Jan 1, so the year's
                                gain on it starts at what it actually cost

Nothing here reads `lots.avg_cost` or `trades.cost_basis_per_share`. That
is not fastidiousness — today those columns happen to hold an annual basis
for almost every lot, because the carried-in positions were imported with a
year-start mark standing in for an acquisition cost and everything else was
opened during the year. An implementation that read them would be correct
on nearly all of the current data and would drift silently as the real
acquisition costs arrive. EBAY's sales are already on the broker's figures;
the rest follow with acquisition-cost-import.

The per-lot arithmetic is the same average-cost replay the backfill uses
(app.services.cost_basis), started from the baseline instead of from zero.
Not a second copy of it: a lot that was carried in AND bought into during
the year has a blended basis, and reproducing that blend a second way is
how the two implementations start disagreeing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from sqlmodel import Session, select

from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    Price,
    TickerBucket,
    Trade,
    TradeAction,
)
from app.services.cost_basis import replay_sale_costs, _walk

_EPS = 1e-9


def shares_held_at(
    as_of: date, *, current_shares: float, trades: Iterable[Trade]
) -> float:
    """How many shares the lot held on `as_of`, per the ledger.

    Worked backwards from what it holds NOW through the trades since
    `as_of`, which is the only formula that does not assume the ledger is
    complete from inception.

    The two obvious alternatives are both wrong, and both were in this
    codebase at once:

      sum of the trades BEFORE as_of -- zero for a lot whose every trade is
      dated this year, even when it demonstrably held shares beforehand.
      ARKG | Chase in production is exactly that: all trades this year, and
      0.6074 shares more on hand than they account for.

      lots.opening_shares -- only as good as whatever wrote it, and for that
      lot nothing did.

    Getting this wrong does not fail. It measures the year from zero and
    reports the position's entire value as this year's gain.
    """
    net_since = sum(
        t.shares if t.action is TradeAction.buy else -t.shares
        for t in trades
        if t.trade_date >= as_of
    )
    return float(current_shares) - net_since


class BaselineMissing(Exception):
    """A lot held shares at the start of the year and has no baseline row.

    Refusing beats answering. Treating that lot as starting from zero does
    not fail -- it returns an ordinary-looking figure in which the
    position's entire year of appreciation is counted as this year's gain.
    """


# `trades.cost_basis_per_share` being NULL means two different things
# depending on which figure is asking, and both rules live here so that
# anyone changing one sees the other.
#
#   ANNUAL   include the sale. Its basis is the year-start mark, which the
#            lot's baseline row supplies, and the cost column has nothing to
#            do with it. Excluding the sale would drop a real gain out of
#            the year.
#
#   TAXABLE  exclude the sale, and count it. Nothing derives an acquisition
#            cost, so NULL here means nobody knows; entering it at zero
#            would report the whole proceeds as taxable gain.
#
# They looked interchangeable while the two bases produced the same number
# on every position. Once the broker's figures reached EBAY they differed by
# about $17,100.


#: A ticker with no row in ticker_buckets. A GROUP of its own rather than an
#: exclusion: the cuts have to add back to the total, and a lot that belongs
#: to no group is a lot that silently leaves the sum. Production is carrying
#: nine of these and every one of them is already closed, so nothing on any
#: screen accounts for them today.
UNCLASSIFIED = "unclassified"


@dataclass(frozen=True)
class AnnualGroup:
    """This year, for one account or one bucket.

    Keyed by NAME. Nothing in this API hands out lot or account UUIDs, and
    (user_id, name) is unique on accounts. The cost is that renaming an
    account would break the join the page makes; there is no rename endpoint
    today, so it is unreachable rather than handled.

    `taxable_realized` is meaningful on the account cut and is always 0.0 on
    the bucket cut -- tax status is an attribute of the ACCOUNT, and a bucket
    spans several, so a per-bucket tax figure would cover a different set of
    lots from the figure beside it.
    """

    name: str
    total: float
    taxable_realized: float


@dataclass(frozen=True)
class AnnualPerformance:
    """Everything the annual card needs, and nothing about tax."""

    realized: float
    unrealized: float
    total: float
    # The denominator this card deliberately does not divide by. With no
    # cash account a buy cannot be told apart from a redeployed sale, so net
    # contributions are unknowable and every computable percentage is wrong
    # in a way that reads as right. The reader gets the number instead.
    starting_value: float
    # Sales excluded because nothing records what the shares cost. Zero is
    # not an answer here: it would report the whole proceeds as gain.
    sales_without_basis: int

    # --- the other half of the identity: what went in and what came out ---
    #
    # Over EVERY lot, like the figures above. These are displayed.
    #
    # NOT "net contributions": with no cash account a purchase cannot be
    # told from a redeployed sale. `cash` and `vested` sum to `net`, and in
    # production they carry opposite signs -- cash going out while vested
    # stock comes in -- which is why they are stated side by side rather
    # than as "net, of which vested".
    flow_cash: float
    flow_vested: float
    flow_net: float

    # --- the reconciliation, over a NARROWER set, and never displayed ---
    #
    #   end value - reconcile_start - reconcile_flow  ==  reconcile_ledger
    #
    # A separate set of terms rather than narrowing the ones above, and the
    # reason is worth keeping. What a lot was worth on January 1 does not
    # depend on whether anybody fetched a quote today -- narrowing
    # `starting_value` by today's price coverage contaminates a
    # well-defined figure with an unrelated gap, and the same goes for
    # `realized`. The first implementation did exactly that and eleven
    # existing tests said so.
    #
    # The identity still needs a consistent set, because a lot with no quote
    # leaves the end value entirely, stays in the start value and the flows,
    # and takes only its unrealized out of the ledger. Four different pieces
    # removed: one missing price would otherwise inflate the disagreement by
    # roughly a whole year-start value while every line of arithmetic stayed
    # correct. So the narrowing happens here, where nothing is on screen.
    #
    # These answer a different question from the ones above -- "how much of
    # January 1 is comparable to today" rather than "what was it worth" --
    # which is why they are extra fields and not a second spelling of the
    # same figure.
    reconcile_start: float
    reconcile_flow: float
    reconcile_ledger: float
    #: Holdings that still hold shares and have no price. NOT lots sold down
    #: to nothing -- their end value is genuinely zero, and their realised
    #: gain is real money that belongs in the total.
    reconcile_excluded: int

    # --- the same year, cut two ways ---
    #
    # A REGROUPING of the walk above, not a second computation: the loop
    # already holds lot.account_id, and the bucket comes from one more fixed
    # query. Nothing is per-lot, so "the annual query count does not grow
    # with the number of holdings" still holds.
    #
    # Each cut SUMS BACK TO `total`, and that is the guard the whole feature
    # rests on -- it pins at once that no lot was dropped, none was counted
    # twice, and the key covers the entire set.
    by_account: tuple["AnnualGroup", ...]
    by_bucket: tuple["AnnualGroup", ...]

    # --- the taxable slice: a DIFFERENT QUESTION, on a different basis ---
    #
    # The three figures above measure from the year-start mark: how much did
    # this year gain. This one measures from what the shares cost: how much
    # has been realised for tax. They were the same number on every position
    # until the broker's figures arrived, which is why the card sat in the
    # annual group carrying a disclosure that only made sense for the other
    # basis.
    #
    # Only tax_type = 'taxable' accounts. Gains in a Roth are not taxed, so
    # including them would describe a different set than the label claims.
    taxable_realized: float
    # Sales whose recorded basis came from a replay anchored on the
    # year-start mark rather than from an acquisition cost. They are IN the
    # taxable total and they are not tax figures.
    taxable_non_acquisition_basis: int
    # Sales with no recorded cost at all. NOT in the taxable total -- NULL
    # here means nobody knows, and unlike the annual basis there is nothing
    # to derive it from. Invisible unless stated.
    taxable_sales_without_basis: int
    # How many taxable sales actually contribute. Without it, $0.00 cannot
    # be told apart from "there were no taxable sales this year" -- and an
    # empty sum reading as a real zero is the exact failure this whole
    # sequence of changes exists to remove.
    taxable_sales_counted: int


def _latest_prices(session: Session, tickers: Iterable[str]) -> dict[str, float]:
    """One query for every price, keyed by ticker.

    Deliberately not one lookup per lot. list_positions does that and pays
    46 statements for 45 holdings; against sqlite and docker each round trip
    is under a millisecond, so nothing local ever shows it.
    """
    wanted = set(tickers)
    if not wanted:
        return {}
    rows = session.exec(select(Price).where(Price.ticker.in_(wanted))).all()
    latest: dict[str, Price] = {}
    for row in rows:
        seen = latest.get(row.ticker)
        if seen is None or row.as_of_date > seen.as_of_date:
            latest[row.ticker] = row
    return {t: float(p.price) for t, p in latest.items()}


@dataclass(frozen=True)
class Flows:
    """Money into the securities, split by whether any of it was money.

    NOT "net contributions". This module already records why that figure is
    unknowable -- with no cash account a purchase cannot be told from a
    redeployed sale -- and calling this that would invite reading a
    negative net as "withdrew that much cash", when the truth can be cash
    going out in one direction and vested stock coming in in the other.

    `cash` and `vested` sum to `net`, so it is a genuine partition -- but in
    production they carry OPPOSITE SIGNS, which is why the interface states
    them side by side rather than as "net, of which vested".
    """

    cash: float
    vested: float
    net: float


def net_flows(trades: Iterable[Trade], *, as_of: date) -> Flows:
    """Purchases minus sales, from `as_of` onward.

    A SUM over the ledger, deliberately not a replay of it. The replay in
    `annual_performance` walks the same trades to a different answer, and
    the two being computed differently is the entire value of comparing
    them: sharing the arithmetic would make the comparison unable to fail.

    Sharing the INPUT is intended. A date filter that disagreed with the
    replay would put a trade dated `as_of` on one side only, manufacturing a
    residual out of nothing -- so the interval is closed here exactly as it
    is there.

    Fee convention follows trades.py::_net_amount: a buy costs gross PLUS
    fees, a sale returns gross MINUS fees. The asymmetry against the cost
    pool -- which takes a purchase at qty * price and ignores its fees -- is
    real, and surfacing it is what the reconciliation is for.
    """
    cash = 0.0
    vested = 0.0
    for trade in trades:
        if trade.trade_date < as_of:
            continue
        gross = trade.shares * trade.price
        fees = trade.fees or 0.0
        if trade.action is TradeAction.buy:
            if trade.kind == "rsu_vest":
                vested += gross + fees
            else:
                cash += gross + fees
        else:
            cash -= gross - fees
    return Flows(cash=cash, vested=vested, net=cash + vested)


def annual_performance(
    session: Session, *, user_id: str, as_of: date
) -> AnnualPerformance:
    """Realised and unrealised gain for the year beginning `as_of`."""
    lots = session.exec(select(Lot).where(Lot.user_id == user_id)).all()
    lot_ids = [lot.id for lot in lots]

    baselines = {
        b.lot_id: b
        for b in session.exec(
            select(AnnualBaseline).where(
                AnnualBaseline.user_id == user_id,
                AnnualBaseline.as_of_date == as_of,
            )
        ).all()
    }

    all_trades = (
        session.exec(select(Trade).where(Trade.lot_id.in_(lot_ids))).all()
        if lot_ids
        else []
    )
    by_lot: dict[object, list[Trade]] = {}
    for t in all_trades:
        by_lot.setdefault(t.lot_id, []).append(t)

    prices = _latest_prices(session, (lot.ticker for lot in lots))

    # ONE query for every ticker, not one per lot. The standing requirement
    # is that this function's statement count does not grow with the number
    # of holdings, and it is checked by COUNTING STATEMENTS rather than by
    # timing -- on sqlite a per-lot query costs nothing and would look fine.
    buckets = {
        row.ticker: row.bucket for row in session.exec(select(TickerBucket)).all()
    }

    accounts = session.exec(select(Account).where(Account.user_id == user_id)).all()
    taxable_account_ids = {a.id for a in accounts if a.tax_type.value == "taxable"}
    account_names = {a.id: a.name for a in accounts}

    realized = 0.0
    taxable_realized = 0.0
    taxable_non_acquisition = 0
    taxable_without_basis = 0
    taxable_counted = 0
    unrealized = 0.0
    starting_value = 0.0
    without_basis = 0
    reconcile_excluded = 0
    reconcile_start = 0.0
    reconcile_ledger = 0.0
    #: Every lot's trades, and the subset belonging to lots the identity can
    #: speak about. Handed to net_flows as two lists so the flows and the
    #: replay see the same rows on each side.
    all_trades: list[Trade] = []
    reconcilable: list[Trade] = []
    account_totals: dict[str, list[float]] = {}
    bucket_totals: dict[str, list[float]] = {}

    def add(into: dict[str, list[float]], key: str, year: float, tax: float) -> None:
        row = into.setdefault(key, [0.0, 0.0])
        row[0] += year
        row[1] += tax

    for lot in lots:
        # This lot's own contribution to the year, accumulated alongside the
        # running totals rather than recomputed afterwards. Recomputing it
        # would be a second implementation of the same walk, and this
        # repository has been bitten more than once by two spellings of one
        # rule drifting apart.
        lot_year = 0.0
        lot_tax = 0.0

        baseline = baselines.get(lot.id)
        every_trade = sorted(
            by_lot.get(lot.id, []), key=lambda t: (t.trade_date, t.created_at)
        )
        # The baseline IS the position on `as_of`, so everything that built
        # it is already counted. Replaying a prior-year purchase on top
        # dilutes the unit cost this year's sales are measured against --
        # 100 held at 20 plus a 2025 buy of 50 at 10 replays to 16.67 and
        # reports 666.67 of gain where 500 happened. Seven trades predate
        # the year in the real data.
        ledger = [t for t in every_trade if t.trade_date >= as_of]

        held_at_start = shares_held_at(
            as_of, current_shares=lot.current_shares, trades=every_trade
        )

        if baseline is None and (
            (lot.opening_shares or 0.0) > _EPS or held_at_start > 1e-4
        ):
            # The lot itself records that it carried shares in, so a missing
            # baseline is an absent record rather than a position that
            # started at zero.
            held = max(float(lot.opening_shares or 0.0), held_at_start)
            raise BaselineMissing(
                f"{lot.ticker} | {account_names.get(lot.account_id, '?')} held "
                f"{held:.4f} shares at {as_of.isoformat()} but has no year-start "
                "baseline. Answering with it treated as zero would count its entire "
                "year of appreciation as this year's gain."
            )

        opening_shares = float(baseline.shares) if baseline else 0.0
        opening_cost = float(baseline.price_per_share) if baseline else 0.0

        has_acquisition = opening_shares > _EPS or any(
            t.action is TradeAction.buy for t in ledger
        )
        sells = [t for t in ledger if t.action is TradeAction.sell]

        is_taxable = lot.account_id in taxable_account_ids

        # Counted straight off the trades, and deliberately not off the
        # backfill's reconciliation: that report is sectioned per lot, so a
        # lot whose ledger does not reconcile is reported whole and the
        # sales inside it never appear as individual lines. A count taken
        # from it is short by an amount that reads as nothing.
        if is_taxable:
            # Counted straight off the trades. A sale with no recorded cost
            # cannot enter a tax total -- NULL means nobody knows, and
            # nothing derives it. This is the opposite of the annual rule
            # one screen up, where the year-start mark supplies a basis;
            # both are right about their own question.
            taxable_without_basis += sum(
                1 for t in sells if t.cost_basis_per_share is None
            )
            if baseline is not None and opening_shares > _EPS:
                # Whatever the replay put in the column started from the
                # year-start mark, so it is not an acquisition cost. A
                # broker figure (broker_gl) or one captured at sale time
                # (recorded) is, and does not count here.
                # In the total, on a year-start mark rather than an
                # acquisition cost. A sale with no recorded basis at all
                # belongs here too when the lot has a mark: the annual
                # figure is knowable even though the tax one is not.
                taxable_non_acquisition += sum(
                    1 for t in sells if t.cost_basis_source == "replayed"
                )

        # Still holding and unpriceable: knowable on January 1, unknowable
        # today. It keeps its place in every displayed figure and drops out
        # of the identity only -- out of the end value, the start value, the
        # flows AND the realised. All four, or the residual becomes the size
        # of whichever ones disagreed; the realised term is the one an
        # obvious implementation forgets, because a lot that sold part of
        # itself this year and holds an unpriced remainder carries real
        # realised P&L. A lot sold down to nothing is NOT excluded: its end
        # value is genuinely zero, not missing.
        price = prices.get(lot.ticker)
        priced = not (price is None and lot.current_shares > _EPS)
        if not priced:
            reconcile_excluded += 1

        # TWO reasons to leave the identity, and both take the whole lot.
        #
        # The `has_acquisition` half is defence, not the guard that keeps
        # the residual honest -- the state it covers is unreachable today.
        # A review read the `continue` below as a leak (the lot's sales
        # would already be in the flows while its realised never reached the
        # ledger, making the residual equal the proceeds), and the reading
        # of the code is right. But a baseline cannot record zero shares, so
        # any lot with one has an acquisition basis; and a lot without one
        # that sold shares necessarily held them on January 1, which
        # BaselineMissing refuses outright. `without_basis += len(sells)`
        # can therefore only run with `sells` empty.
        #
        # Written in anyway, because the rule then reads as one thing -- a
        # lot the ledger cannot speak about leaves the identity -- rather
        # than as a coincidence between two guards elsewhere. What actually
        # holds it up is pinned by the two tests in
        # TestALotWithNoAcquisitionBasisCannotHaveSales; relax either and
        # they go red, which is the only warning anyone gets that this line
        # has started doing real work.
        #
        # `reconcile_excluded` counts only the price case. It exists to be
        # compared against summary.positions_missing_price, and a second
        # reason folded into it would make that comparison fire on something
        # it does not describe.
        reconcilable_lot = priced and has_acquisition

        starting_value += opening_shares * opening_cost
        all_trades.extend(ledger)
        if reconcilable_lot:
            reconcile_start += opening_shares * opening_cost
            reconcilable.extend(ledger)

        if not has_acquisition:
            # No baseline and no purchase: nothing says what these shares
            # cost, so their sales stay out of the total rather than
            # entering it at zero.
            without_basis += len(sells)
            add(account_totals, account_names.get(lot.account_id, ""), lot_year, lot_tax)
            add(bucket_totals, buckets.get(lot.ticker, UNCLASSIFIED), lot_year, lot_tax)
            continue

        steps = [(t.action.value, t.shares, t.price) for t in ledger]
        costs = replay_sale_costs(
            opening_shares=opening_shares, opening_cost=opening_cost, trades=steps
        )
        for sale, cost in zip(sells, costs):
            proceeds = sale.price * sale.shares - (sale.fees or 0.0)
            realized += proceeds - cost * sale.shares
            lot_year += proceeds - cost * sale.shares
            if reconcilable_lot:
                reconcile_ledger += proceeds - cost * sale.shares

            if is_taxable and sale.cost_basis_per_share is not None:
                # The one place in this module that reads the cost column as
                # an amount, because this is the figure that question is
                # about. The annual numbers above still may not, and a test
                # holds both halves: rewriting costs must move this and
                # leave those alone.
                taxable_realized += proceeds - (
                    float(sale.cost_basis_per_share) * sale.shares
                )
                lot_tax += proceeds - (
                    float(sale.cost_basis_per_share) * sale.shares
                )
                taxable_counted += 1

        _, final_unit, _ = _walk(opening_shares, opening_cost, steps)
        if price is not None and lot.current_shares > _EPS:
            unrealized += (price - final_unit) * lot.current_shares
            lot_year += (price - final_unit) * lot.current_shares
            reconcile_ledger += (price - final_unit) * lot.current_shares

        add(account_totals, account_names.get(lot.account_id, ""), lot_year, lot_tax)
        add(bucket_totals, buckets.get(lot.ticker, UNCLASSIFIED), lot_year, lot_tax)

    flows = net_flows(all_trades, as_of=as_of)
    reconcile_flows = net_flows(reconcilable, as_of=as_of)

    return AnnualPerformance(
        realized=realized,
        unrealized=unrealized,
        total=realized + unrealized,
        starting_value=starting_value,
        sales_without_basis=without_basis,
        flow_cash=flows.cash,
        flow_vested=flows.vested,
        flow_net=flows.net,
        reconcile_start=reconcile_start,
        reconcile_flow=reconcile_flows.net,
        reconcile_ledger=reconcile_ledger,
        reconcile_excluded=reconcile_excluded,
        by_account=tuple(
            AnnualGroup(name=k, total=v[0], taxable_realized=v[1])
            for k, v in sorted(account_totals.items())
        ),
        by_bucket=tuple(
            AnnualGroup(name=k, total=v[0], taxable_realized=v[1])
            for k, v in sorted(bucket_totals.items())
        ),
        taxable_realized=taxable_realized,
        taxable_non_acquisition_basis=taxable_non_acquisition,
        taxable_sales_without_basis=taxable_without_basis,
        taxable_sales_counted=taxable_counted,
    )

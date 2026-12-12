"""This year's P&L, cut by account and by bucket.

A REGROUPING, not a second computation. `annual_performance` already walks
every lot and already holds `lot.account_id`; the bucket comes from one more
fixed query over ticker_buckets. Nothing here is per-lot, so the standing
requirement that the annual query count does not grow with the number of
holdings still holds.

THE GUARD IS THE SUM. Each cut must add back to the same total, and that one
assertion pins three separate things at once: no lot was dropped, no lot was
counted twice, and the grouping key covers the whole set. It is the only
thing that would notice the nine unbucketed lots production is carrying --
all nine already closed, so no interface element exists to show them.

THE TWO FIXTURE LOTS MUST BE DIFFERENT LOTS. One unbucketed, one closed this
year. Combine them into a single lot that is both and the two requirements
are satisfied by the same row, so an implementation that handles only one of
them still passes. There is a probe below that demonstrates exactly that.

Keys are ACCOUNT NAMES, not ids. This API hands out no lot or account UUIDs
(see trade-history), and (user_id, name) is unique.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    Price,
    TaxType,
    TickerBucket,
    Trade,
    TradeAction,
)
from app.services.annual import annual_performance

USER = "user-under-test"
JAN1 = date(2026, 1, 1)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name, tax_type=TaxType.taxable):
    a = Account(user_id=USER, name=name, tax_type=tax_type)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker, **kw):
    if kw.get("avg_cost") is not None:
        kw.setdefault("avg_cost_source", "markdown")
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker, **kw)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _baseline(session, lot, shares, price):
    session.add(
        AnnualBaseline(
            user_id=USER,
            lot_id=lot.id,
            as_of_date=JAN1,
            shares=shares,
            price_per_share=price,
            source="jan1_statement",
        )
    )
    session.commit()


def _trade(session, lot, action, shares, price, day, **kw):
    session.add(
        Trade(
            lot_id=lot.id,
            action=TradeAction(action),
            shares=shares,
            price=price,
            trade_date=date.fromisoformat(day),
            **kw,
        )
    )
    session.commit()


def _price(session, ticker, price, day="2026-08-13"):
    session.add(Price(ticker=ticker, as_of_date=date.fromisoformat(day), price=price))
    session.commit()


def _bucket(session, ticker, bucket):
    session.add(TickerBucket(ticker=ticker, bucket=bucket))
    session.commit()


def by_name(rows):
    return {r.name: r for r in rows}


class TestByAccount:
    def test_each_account_gets_its_own_figure_keyed_by_name(self, session):
        chase = _account(session, "Chase")
        roth = _account(session, "Roth IRA", tax_type=TaxType.tax_free)

        a = _lot(session, chase, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, a, 100, 10.0)
        _price(session, "AAA", 12.0)

        b = _lot(session, roth, "BBB", current_shares=50, avg_cost=20.0)
        _baseline(session, b, 50, 20.0)
        _price(session, "BBB", 26.0)

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        rows = by_name(out.by_account)
        # Names, not ids: nothing in this API hands out account UUIDs.
        assert set(rows) == {"Chase", "Roth IRA"}
        assert rows["Chase"].total == pytest.approx(100 * 2.0)
        assert rows["Roth IRA"].total == pytest.approx(50 * 6.0)

    def test_the_taxable_figure_rides_along_on_the_account_cut(self, session):
        # Realised for tax is an ACCOUNT-shaped question -- tax_type is an
        # attribute of the account -- so it belongs on this cut and not on
        # the bucket one.
        chase = _account(session, "Chase")
        roth = _account(session, "Roth IRA", tax_type=TaxType.tax_free)

        a = _lot(session, chase, "AAA", current_shares=60, avg_cost=10.0)
        _baseline(session, a, 100, 10.0)
        _trade(session, a, "sell", 40, 15.0, "2026-03-01",
               cost_basis_per_share=9.0, cost_basis_source="broker_gl",
               cost_basis_broker="etrade")
        _price(session, "AAA", 12.0)

        b = _lot(session, roth, "BBB", current_shares=50, avg_cost=20.0)
        _baseline(session, b, 50, 20.0)
        _price(session, "BBB", 26.0)

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        rows = by_name(out.by_account)
        assert rows["Chase"].taxable_realized == pytest.approx(40 * (15.0 - 9.0))
        # Tax-free: the question does not apply. Zero would be a claim.
        assert rows["Roth IRA"].taxable_realized == 0.0


class TestByBucket:
    def test_each_bucket_gets_its_own_figure(self, session):
        chase = _account(session, "Chase")
        a = _lot(session, chase, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, a, 100, 10.0)
        _price(session, "AAA", 12.0)
        _bucket(session, "AAA", "broad")

        b = _lot(session, chase, "BBB", current_shares=50, avg_cost=20.0)
        _baseline(session, b, 50, 20.0)
        _price(session, "BBB", 26.0)
        _bucket(session, "BBB", "china")

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        rows = by_name(out.by_bucket)
        assert rows["broad"].total == pytest.approx(200.0)
        assert rows["china"].total == pytest.approx(300.0)

    def test_a_ticker_with_no_bucket_lands_in_unclassified(self, session):
        chase = _account(session, "Chase")
        a = _lot(session, chase, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, a, 100, 10.0)
        _price(session, "AAA", 12.0)
        _bucket(session, "AAA", "broad")

        z = _lot(session, chase, "ZZZ", current_shares=10, avg_cost=5.0)
        _baseline(session, z, 10, 5.0)
        _price(session, "ZZZ", 9.0)
        # deliberately no bucket for ZZZ

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        rows = by_name(out.by_bucket)
        assert "unclassified" in rows
        assert rows["unclassified"].total == pytest.approx(10 * 4.0)


class TestTheSumIsTheGuard:
    def test_both_cuts_add_back_to_the_total(self, session):
        """The fixture's two awkward lots are DIFFERENT lots, on purpose.

        `orphan` is unbucketed but still held. `closed` was emptied this
        year and so appears in no holdings table. One lot that was both
        would let a single row satisfy both requirements at once, and an
        implementation handling only one of them would still pass -- the
        probe for 1.5 demonstrates that.
        """
        chase = _account(session, "Chase")
        roth = _account(session, "Roth IRA", tax_type=TaxType.tax_free)

        normal = _lot(session, chase, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, normal, 100, 10.0)
        _price(session, "AAA", 12.0)
        _bucket(session, "AAA", "broad")

        orphan = _lot(session, roth, "ZZZ", current_shares=10, avg_cost=5.0)
        _baseline(session, orphan, 10, 5.0)
        _price(session, "ZZZ", 9.0)  # held, priced, and NOT bucketed

        closed = _lot(session, chase, "CCC", current_shares=0, avg_cost=7.0)
        _baseline(session, closed, 30, 7.0)
        _trade(session, closed, "sell", 30, 11.0, "2026-04-01",
               cost_basis_per_share=7.0, cost_basis_source="replayed")
        _bucket(session, "CCC", "china")  # bucketed, but sold to nothing

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        assert sum(r.total for r in out.by_account) == pytest.approx(out.total)
        assert sum(r.total for r in out.by_bucket) == pytest.approx(out.total)
        # And the awkward lots really are in there, or the sums above would
        # agree for the wrong reason.
        assert "unclassified" in by_name(out.by_bucket)
        assert by_name(out.by_bucket)["china"].total == pytest.approx(30 * 4.0)

    def test_the_taxable_cut_also_adds_back(self, session):
        chase = _account(session, "Chase")
        lot = _lot(session, chase, "AAA", current_shares=60, avg_cost=10.0)
        _baseline(session, lot, 100, 10.0)
        _trade(session, lot, "sell", 40, 15.0, "2026-03-01",
               cost_basis_per_share=9.0, cost_basis_source="broker_gl",
               cost_basis_broker="etrade")
        _price(session, "AAA", 12.0)

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        assert sum(r.taxable_realized for r in out.by_account) == pytest.approx(
            out.taxable_realized
        )


class TestRefusalIsWholesale:
    def test_a_missing_baseline_withholds_the_cuts_too(self, session):
        """Not "that group cannot be computed" -- nothing is computed.

        Refusing per group would leave the cuts unable to add back to the
        total, which is the one guard this change rests on. The endpoint
        already answers 409 wholesale; one rule, not two.
        """
        from app.services.annual import BaselineMissing

        chase = _account(session, "Chase")
        ok = _lot(session, chase, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, ok, 100, 10.0)
        _price(session, "AAA", 12.0)

        bad = _lot(session, chase, "BBB", current_shares=50, avg_cost=20.0)
        _price(session, "BBB", 26.0)  # held at Jan 1, and no baseline

        with pytest.raises(BaselineMissing):
            annual_performance(session, user_id=USER, as_of=JAN1)

"""The three new columns must not move a single figure on any screen.

They are storage for a later feature (#16's per-disposal detail) and a
reconciliation aid, nothing else. The two amount columns are in the
BROKER'S terms: the broker splits its own proceeds against its own cost,
and the share counts do not even agree -- Chase reports DIS at 40.9551
shares where this ledger replays to 40.6873. Adding them to anything this
app computes produces a number that answers no question.

So there are two assertions here, and the second is the one with teeth:
NULL changes nothing (the columns are optional), and a value changes
nothing either (they are never read). The first alone would pass against a
service that happily added them in the moment anyone filled them.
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


def _sold_lot(session):
    acct = Account(user_id=USER, name="Chase", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    lot = Lot(user_id=USER, account_id=acct.id, ticker="MCHI",
              current_shares=60, avg_cost=20.0, avg_cost_source="markdown", opening_shares=100,
              opening_cost_per_share=20.0, opening_date=JAN1)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    session.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                               shares=100, price_per_share=20.0,
                               source="jan1_statement"))
    session.add(Price(ticker="MCHI", as_of_date=date(2026, 6, 30), price=25.0))
    session.commit()
    return lot


def _sale(session, lot, **kw):
    fields = dict(lot_id=lot.id, action=TradeAction.sell, shares=40,
                  price=30.0, trade_date=date(2026, 3, 1),
                  cost_basis_per_share=12.0, cost_basis_source="broker_gl",
                  cost_basis_broker="chase")
    fields.update(kw)
    trade = Trade(**fields)
    session.add(trade)
    session.commit()
    session.refresh(trade)
    return trade


class TestTheBrokerTermColumnsAreNeverRead:
    def test_a_sale_with_them_null_reports_what_it_always_did(self, session):
        lot = _sold_lot(session)
        _sale(session, lot)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        # Measured from the year-start mark of 20, unchanged by the columns.
        assert out.realized == pytest.approx(40 * (30.0 - 20.0))
        # And the taxable figure from the acquisition cost of 12.
        assert out.taxable_realized == pytest.approx(40 * (30.0 - 12.0))

    def test_filling_them_in_moves_nothing(self, session):
        lot = _sold_lot(session)
        _sale(session, lot)
        before = annual_performance(session, user_id=USER, as_of=JAN1)

        trade = session.get(Trade, _sale(session, lot,
                                         trade_date=date(2026, 3, 2)).id)
        trade.realized_short_term_broker = -999_999.0
        trade.realized_long_term_broker = 888_888.0
        session.add(trade)
        session.commit()

        after = annual_performance(session, user_id=USER, as_of=JAN1)
        # The second sale moves the totals; the absurd broker figures on it
        # must not. So the comparison is against the same two sales with
        # those columns empty, not against `before`.
        trade.realized_short_term_broker = None
        trade.realized_long_term_broker = None
        session.add(trade)
        session.commit()
        cleared = annual_performance(session, user_id=USER, as_of=JAN1)

        assert after.realized == pytest.approx(cleared.realized)
        assert after.taxable_realized == pytest.approx(cleared.taxable_realized)
        assert after.realized != pytest.approx(before.realized)  # control


class TestTheBrokerColumnDoesNotChangeTheCounts:
    def test_a_broker_gl_sale_still_does_not_count_as_non_acquisition(
        self, session
    ):
        # The disclosure line on the taxable card reads these counts. A
        # broker statement IS an acquisition cost, so naming the broker must
        # not push the sale into the "based on a year-start mark" count.
        lot = _sold_lot(session)
        _sale(session, lot)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 0
        assert out.taxable_sales_without_basis == 0

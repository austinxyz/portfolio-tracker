"""The Jan-1 baseline table.

The point of a separate table is stated in design.md D1 and is worth
repeating where the tests live: the two obvious places to put this are the
columns `acquisition-cost-import` is going to overwrite, and a table
`refresh_prices` writes to. Both would lose the reconciliation origin
without any error, which is the failure this whole change exists to
prevent.

Constraints are asserted against a real sqlite session rather than read off
the model, because the model half and the migration half are written
separately and only the database enforces either of them.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, AnnualBaseline, Lot, TaxType

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def lot(session):
    acct = Account(user_id=USER, name="E*TRADE", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    row = Lot(user_id=USER, account_id=acct.id, ticker="EBAY",
              current_shares=2622, avg_cost=87.10, avg_cost_source="markdown")
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _baseline(lot, **kw):
    fields = dict(
        user_id=USER,
        lot_id=lot.id,
        as_of_date=date(2026, 1, 1),
        shares=3150,
        price_per_share=87.10,
        source="jan1_statement",
    )
    fields.update(kw)
    return AnnualBaseline(**fields)


def test_a_baseline_can_be_written_and_read_back(session, lot):
    session.add(_baseline(lot))
    session.commit()
    got = session.exec(select(AnnualBaseline)).one()
    assert got.lot_id == lot.id
    assert got.as_of_date == date(2026, 1, 1)
    assert got.shares == pytest.approx(3150)
    assert got.price_per_share == pytest.approx(87.10)
    assert got.source == "jan1_statement"


def test_one_baseline_per_lot_per_date(session, lot):
    # Without this, seeding twice appends a second opinion of the same fact
    # and every later sum silently doubles that lot's contribution.
    session.add(_baseline(lot))
    session.commit()
    session.add(_baseline(lot, price_per_share=99.99))
    with pytest.raises(IntegrityError):
        session.commit()


def test_an_unknown_source_is_refused(session, lot):
    # A baseline whose origin is unrecorded is exactly the state this table
    # was added to remove; an unconstrained free-text column would allow it
    # back in through a typo.
    session.add(_baseline(lot, source="wherever"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_zero_or_negative_shares_are_refused(session, lot):
    # A baseline of zero shares is not "held nothing" -- a lot that held
    # nothing gets no row at all. Zero here would divide the year's gain by
    # a position that never existed.
    session.add(_baseline(lot, shares=0))
    with pytest.raises(IntegrityError):
        session.commit()


def test_zero_or_negative_price_is_refused(session, lot):
    # Same shape as the avg_cost = 0 lots that started this whole sequence:
    # a zero mark makes the entire year's value look like gain.
    session.add(_baseline(lot, price_per_share=-1))
    with pytest.raises(IntegrityError):
        session.commit()

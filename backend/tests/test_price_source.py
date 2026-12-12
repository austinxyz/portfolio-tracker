"""Where a stored price came from, and why the column may be empty.

The table now holds two kinds of figure. `history` is a close read off a
date-indexed bar; `manual` is whatever a caller handed to `record_prices`.
They are not interchangeable, and before this column nothing in the row said
which one it was — the old fetch stored a live last-trade price and filed it
under the run date, which is indistinguishable from a close once a day has
passed.

NULL is a third state and it is deliberate. Rows written before this column
existed have no knowable provenance, and neither do rows for tickers that
are no longer held: the refresh only fetches tickers on active lots, so a
cleared-out position's old rows are never revisited. A `not null` column
would have no honest value to put in them.

Asserted against a real session rather than read off the model, because the
constraint is declared twice — here and in migration 0010 — and only the
database enforces either declaration.
"""

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Price


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.mark.parametrize("source", ["history", "manual", None])
def test_the_three_valid_states_are_accepted(session, source):
    session.add(
        Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0,
              price_source=source)
    )
    session.commit()  # must not raise


def test_an_unknown_source_is_refused(session):
    # The other half. A constraint that accepts everything passes all three
    # cases above.
    session.add(
        Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0,
              price_source="guesswork")
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_the_default_is_null_not_a_sentinel(session):
    # Omitting it must leave it genuinely empty. A default of 'history'
    # would label every legacy row as a close it never was.
    row = Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0)
    session.add(row)
    session.commit()
    session.refresh(row)
    assert row.price_source is None


def test_a_row_with_no_source_is_still_a_usable_price(session):
    # The read path predates this column and must not start filtering on it.
    session.add(
        Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0)
    )
    session.commit()
    found = session.exec(select(Price).where(Price.ticker == "NVDA")).one()
    assert found.price == 100.0


def test_get_latest_price_ignores_the_new_column(session):
    # The read path predates price_source. Adding a column must not make it
    # start preferring, filtering, or ordering by provenance -- production
    # rows are all NULL until the first range fetch runs, and they must keep
    # working exactly as before.
    from app.services.prices import get_latest_price

    session.add(Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0))
    session.add(
        Price(ticker="NVDA", as_of_date=date(2026, 8, 12), price=101.0,
              price_source="history")
    )
    session.commit()

    latest = get_latest_price(session, "NVDA")
    assert latest is not None
    assert latest.as_of_date == date(2026, 8, 12)
    assert latest.price == 101.0


def test_a_null_source_row_is_returned_when_it_is_the_newest(session):
    # The mirror case, and the one that actually bites: if the read path
    # filtered on provenance at all, this row would vanish and the position
    # would read as having no quote.
    from app.services.prices import get_latest_price

    session.add(
        Price(ticker="NVDA", as_of_date=date(2026, 8, 11), price=100.0,
              price_source="history")
    )
    session.add(Price(ticker="NVDA", as_of_date=date(2026, 8, 12), price=101.0))
    session.commit()

    latest = get_latest_price(session, "NVDA")
    assert latest is not None and latest.price == 101.0
    assert latest.price_source is None

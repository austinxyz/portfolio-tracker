"""The set of things trades.cost_basis_source is allowed to say.

`broker_gl` is added here rather than reusing `imported`. That one means a
figure transcribed out of positions.md by hand; this one means a figure read
off the broker's Gain & Loss statement. They differ in exactly the way that
matters for the column's purpose — it feeds a total labelled taxable, and a
transcription is not a tax document. When a reconciliation fails later, the
first useful question is which of the two a number came from.

Asserted against a real session rather than read off the model, because the
constraint is declared twice (here and in the migration) and only the
database enforces either declaration.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine

from app.models import Account, Lot, TaxType, Trade, TradeAction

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


def _sell(lot, source):
    return Trade(
        lot_id=lot.id,
        action=TradeAction.sell,
        shares=213,
        price=89.42,
        trade_date=date(2026, 3, 2),
        cost_basis_per_share=63.84,
        cost_basis_source=source,
        # 0009 pairs 'broker_gl' with a named broker in both directions, so
        # this cannot be filled in unconditionally. Which broker is not what
        # this file is about -- see test_cost_basis_broker.py for the pair.
        cost_basis_broker="etrade" if source == "broker_gl" else None,
    )


def test_broker_gl_is_accepted(session, lot):
    session.add(_sell(lot, "broker_gl"))
    session.commit()  # must not raise


@pytest.mark.parametrize("source", ["recorded", "replayed", "unwound", "imported"])
def test_the_four_existing_values_still_work(session, lot, source):
    # Widening a CHECK by rewriting it is how you lose a value you meant to
    # keep, and nothing says so until a write that used to succeed starts
    # failing in production.
    session.add(_sell(lot, source))
    session.commit()


def test_an_unknown_source_is_still_refused(session, lot):
    # The other half. A widened constraint that accepts everything passes
    # every test above.
    session.add(_sell(lot, "guesswork"))
    with pytest.raises(IntegrityError):
        session.commit()

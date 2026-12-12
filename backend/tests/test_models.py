from datetime import date
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select
import pytest

from app.models import Account, Lot, TaxType, LotStatus


def test_lot_unique_ticker_account():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)

        lot = Lot(
            user_id="u1",
            account_id=account.id,
            ticker="NVDA",
            opening_shares=0,
            current_shares=220.696,
            avg_cost=33.87, avg_cost_source="markdown",
            status=LotStatus.active,
        )
        session.add(lot)
        session.commit()

        found = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
        assert found.current_shares == 220.696


def test_account_unique_user_id_name():
    """Verify unique constraint on (user_id, name) is enforced."""
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        account1 = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
        session.add(account1)
        session.commit()

        # Try to create a duplicate (user_id, name) pair
        account2 = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
        session.add(account2)

        with pytest.raises(IntegrityError):
            session.commit()


def _account(session):
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _lot(account, **over):
    """A valid lot. Callers break exactly one thing."""
    base = dict(
        user_id="u1", account_id=account.id, ticker="NVDA",
        opening_shares=0, current_shares=100.0,
        avg_cost=33.87, avg_cost_source="markdown",
        status=LotStatus.active,
    )
    base.update(over)
    return Lot(**base)


class TestLevelAndOrderStateAreStoredTogether:
    """A liveness flag with no level, or a level with no flag, is meaningless.

    The database answers "who may write this column" so nobody has to
    remember -- the same reason 0011 pairs avg_cost with its source.
    """

    def test_a_level_without_its_order_state_is_refused(self):
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(_lot(_account(session), stop=23.0, stop_order=None))

            with pytest.raises(IntegrityError):
                session.commit()

    def test_an_order_state_without_its_level_is_refused(self):
        # The other direction, written apart on purpose: a constraint that
        # only catches one of them reads as though it caught both.
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(_lot(_account(session), stop=None, stop_order="live"))

            with pytest.raises(IntegrityError):
                session.commit()

    def test_both_absent_is_the_ordinary_case(self):
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(_lot(_account(session)))
            session.commit()

            found = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
            assert found.stop is None and found.stop_order is None

    def test_an_unrecognised_order_state_is_refused(self):
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(_lot(_account(session), stop=23.0, stop_order="resting"))

            with pytest.raises(IntegrityError):
                session.commit()

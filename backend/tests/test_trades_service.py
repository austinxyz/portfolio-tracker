import pytest
from datetime import date

from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction
from app.services.trades import record_trade


def _seeded_session(with_lot: bool = True):
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    if with_lot:
        lot = Lot(user_id="u1", account_id=account.id, ticker="NVDA",
                   current_shares=10, avg_cost=100.0, avg_cost_source="markdown")
        session.add(lot)
        session.commit()
    return session


def test_record_buy_updates_avg_cost():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="buy", shares=10, price=200.0, trade_date=date(2026, 1, 1))
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.current_shares == 20
    assert lot.avg_cost == 150.0  # (10*100 + 10*200) / 20


def test_record_sell_reduces_shares_keeps_avg_cost():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=4, price=300.0, trade_date=date(2026, 1, 1))
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.current_shares == 6
    assert lot.avg_cost == 100.0


def test_record_sell_more_than_held_raises():
    session = _seeded_session()
    with pytest.raises(ValueError, match="only 10"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="sell", shares=99, price=300.0, trade_date=date(2026, 1, 1))


def test_record_buy_creates_lot_when_missing():
    session = _seeded_session(with_lot=False)
    record_trade(session, user_id="u1", ticker="AVGO", account_name="Chase",
                 action="buy", shares=5, price=400.0, trade_date=date(2026, 1, 1))
    lot = session.exec(select(Lot).where(Lot.ticker == "AVGO")).one()
    assert lot.opening_shares == 0
    assert lot.current_shares == 5
    assert lot.avg_cost == 400.0


def test_record_sell_without_existing_lot_raises():
    session = _seeded_session(with_lot=False)
    with pytest.raises(ValueError, match="no lot"):
        record_trade(session, user_id="u1", ticker="AVGO", account_name="Chase",
                     action="sell", shares=1, price=400.0, trade_date=date(2026, 1, 1))


def test_record_sell_to_zero_closes_lot():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=10, price=300.0, trade_date=date(2026, 1, 1))
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.current_shares == 0
    assert lot.status.value == "closed"


def test_record_trade_no_account_raises():
    session = _seeded_session()
    with pytest.raises(ValueError, match="no account"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="NoSuchAccount",
                     action="buy", shares=1, price=100.0, trade_date=date(2026, 1, 1))


def test_rebuy_into_closed_lot_reactivates_and_resets_cost_basis():
    session = _seeded_session()
    # Sell to exactly zero -> lot closes.
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=10, price=300.0, trade_date=date(2026, 1, 1))
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.status.value == "closed"
    assert lot.current_shares == 0

    # Buying again is the only way to re-enter a closed lot in v1.
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="buy", shares=3, price=500.0, trade_date=date(2026, 1, 2))
    session.refresh(lot)
    assert lot.status.value == "active"
    assert lot.current_shares == 3
    # Old (closed) cost basis is discarded; avg_cost reflects only the new buy.
    assert lot.avg_cost == 500.0


def test_rebuy_into_closed_lot_resets_opening_fields():
    """A reopened lot must not carry the stale opening_shares/opening_date/
    opening_cost_per_share belonging to the fully-realized prior position
    (e.g. real migrated data where opening_* was set on the original open)."""
    session = _seeded_session()
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    lot.opening_shares = 10
    lot.opening_date = date(2020, 1, 1)
    lot.opening_cost_per_share = 100.0
    session.add(lot)
    session.commit()

    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=10, price=300.0, trade_date=date(2026, 1, 1))
    session.refresh(lot)
    assert lot.status.value == "closed"

    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="buy", shares=3, price=500.0, trade_date=date(2026, 1, 2))
    session.refresh(lot)
    assert lot.opening_shares == 0
    assert lot.opening_date is None
    assert lot.opening_cost_per_share is None


def test_buy_zero_shares_raises_value_error_not_zero_division():
    session = _seeded_session(with_lot=False)
    with pytest.raises(ValueError, match="shares must be positive"):
        record_trade(session, user_id="u1", ticker="AVGO", account_name="Chase",
                     action="buy", shares=0, price=400.0, trade_date=date(2026, 1, 1))


def test_buy_negative_shares_raises():
    session = _seeded_session()
    with pytest.raises(ValueError, match="shares must be positive"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="buy", shares=-5, price=400.0, trade_date=date(2026, 1, 1))


def test_sell_zero_shares_raises():
    session = _seeded_session()
    with pytest.raises(ValueError, match="shares must be positive"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="sell", shares=0, price=400.0, trade_date=date(2026, 1, 1))


def test_buy_nonpositive_price_raises():
    session = _seeded_session()
    with pytest.raises(ValueError, match="price must be positive"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="buy", shares=1, price=0.0, trade_date=date(2026, 1, 1))
    with pytest.raises(ValueError, match="price must be positive"):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="buy", shares=1, price=-10.0, trade_date=date(2026, 1, 1))


# --- the cost basis behind each sale -------------------------------------
#
# record_trade already holds this number when it runs -- lot.avg_cost is
# the per-share acquisition cost at that instant -- and has been throwing
# it away. Persisting it is what makes realised P&L exist at all.
#
# Buys keep NULL. A buy's cost basis is its own price, and a column that
# always duplicates another column eventually diverges from it.


def _sold_trade(session):
    return session.exec(select(Trade).where(Trade.action == TradeAction.sell)).one()


def test_a_sell_records_the_lots_cost_basis():
    session = _seeded_session()  # lot holds 10 @ 100.00
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=4, price=300.0, trade_date=date(2026, 1, 1))

    assert _sold_trade(session).cost_basis_per_share == 100.0


def test_the_cost_basis_is_the_weighted_average_not_the_last_buy():
    # 10 @ 10 then 10 @ 20 averages to 15. An implementation that grabbed
    # the most recent purchase price would record 20 and look plausible on
    # every single-purchase position -- which is most of them.
    session = _seeded_session(with_lot=False)
    for price in (10.0, 20.0):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="buy", shares=10, price=price, trade_date=date(2026, 1, 1))
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=5, price=99.0, trade_date=date(2026, 2, 1))

    assert _sold_trade(session).cost_basis_per_share == 15.0


def test_two_sells_from_one_lot_record_the_same_cost_basis():
    # Selling does not move an average cost, so the second sale must carry
    # the same figure as the first.
    session = _seeded_session()
    for _ in range(2):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="sell", shares=2, price=300.0, trade_date=date(2026, 1, 1))

    rows = session.exec(select(Trade).where(Trade.action == TradeAction.sell)).all()
    assert [r.cost_basis_per_share for r in rows] == [100.0, 100.0]


def test_a_buy_records_no_cost_basis():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="buy", shares=5, price=120.0, trade_date=date(2026, 1, 1))

    bought = session.exec(select(Trade).where(Trade.action == TradeAction.buy)).one()
    # None, not 0. Zero would make realised P&L equal the whole proceeds.
    assert bought.cost_basis_per_share is None


# --- refusing a sale whose cost basis cannot be trusted -------------------
#
# A lot reaches avg_cost = 0 two ways: implicit creation before the first
# buy, and the import script, which writes lots and trades directly
# without going through record_trade. Twelve lots in the production
# database are in that state right now.
#
# The failure being prevented is not an error, it is a silent fake: cost
# basis 0 makes realised P&L equal the entire proceeds, which renders as a
# large green gain with nothing anywhere to flag it.


def _zero_cost_session():
    session = _seeded_session(with_lot=False)
    account = session.exec(select(Account)).one()
    lot = Lot(user_id="u1", account_id=account.id, ticker="KWEB",
              current_shares=200, avg_cost=0, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    return session


def test_selling_without_a_trustworthy_cost_basis_raises():
    session = _zero_cost_session()
    with pytest.raises(ValueError) as exc:
        record_trade(session, user_id="u1", ticker="KWEB", account_name="Chase",
                     action="sell", shares=50, price=28.11, trade_date=date(2026, 5, 18))

    # The caller is a language model on MCP. The message has to let it fix
    # the call on the first retry rather than guess, so the parameter name
    # appears verbatim.
    assert "cost_basis_per_share" in str(exc.value)


def test_a_refused_sale_leaves_nothing_behind():
    session = _zero_cost_session()
    with pytest.raises(ValueError):
        record_trade(session, user_id="u1", ticker="KWEB", account_name="Chase",
                     action="sell", shares=50, price=28.11, trade_date=date(2026, 5, 18))
    session.rollback()

    assert session.exec(select(Trade)).all() == []
    lot = session.exec(select(Lot).where(Lot.ticker == "KWEB")).one()
    assert lot.current_shares == 200
    assert lot.status == LotStatus.active


def test_supplying_the_cost_basis_records_the_sale_and_repairs_the_lot():
    session = _zero_cost_session()
    record_trade(session, user_id="u1", ticker="KWEB", account_name="Chase",
                 action="sell", shares=50, price=28.11, trade_date=date(2026, 5, 18),
                 cost_basis_per_share=22.40)

    sold = _sold_trade(session)
    assert sold.cost_basis_per_share == 22.40
    # Repairs the lot too, so the next sale does not ask again -- and so
    # the position's unrealised P&L stops equalling its whole market value.
    lot = session.exec(select(Lot).where(Lot.ticker == "KWEB")).one()
    assert lot.avg_cost == 22.40


def test_the_parameter_is_refused_when_there_is_nothing_to_repair():
    session = _seeded_session()  # lot already holds 10 @ 100.00
    with pytest.raises(ValueError):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="sell", shares=1, price=300.0, trade_date=date(2026, 1, 1),
                     cost_basis_per_share=1.00)
    session.rollback()

    # Asserted on the stored value, not on the exception. "Refused" and
    # "refused after already overwriting it" raise identically.
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.avg_cost == 100.0


def test_the_parameter_is_refused_on_a_buy():
    session = _seeded_session()
    with pytest.raises(ValueError):
        record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                     action="buy", shares=1, price=300.0, trade_date=date(2026, 1, 1),
                     cost_basis_per_share=50.0)


@pytest.mark.parametrize("bad", [0, -1.0, float("nan"), float("inf")])
def test_the_parameter_must_be_a_finite_positive_number(bad):
    # float('nan') <= 0 is False, so a naive positivity check lets NaN
    # through and it propagates into every arithmetic result downstream.
    session = _zero_cost_session()
    with pytest.raises(ValueError):
        record_trade(session, user_id="u1", ticker="KWEB", account_name="Chase",
                     action="sell", shares=50, price=28.11, trade_date=date(2026, 5, 18),
                     cost_basis_per_share=bad)
    session.rollback()
    assert session.exec(select(Trade)).all() == []


def test_a_sell_records_where_its_cost_basis_came_from():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="sell", shares=4, price=300.0, trade_date=date(2026, 1, 1))

    # 'recorded' is the only one of the four that was observed rather than
    # derived -- it is what the backfill must never overwrite.
    assert _sold_trade(session).cost_basis_source == "recorded"


def test_a_buy_records_neither_basis_nor_source():
    session = _seeded_session()
    record_trade(session, user_id="u1", ticker="NVDA", account_name="Chase",
                 action="buy", shares=5, price=120.0, trade_date=date(2026, 1, 1))

    bought = session.exec(select(Trade).where(Trade.action == TradeAction.buy)).one()
    assert bought.cost_basis_per_share is None
    assert bought.cost_basis_source is None


def test_the_repair_path_is_also_recorded():
    # Supplied by the caller rather than read off the lot, but still
    # observed at the moment of the sale -- not derived afterwards.
    session = _zero_cost_session()
    record_trade(session, user_id="u1", ticker="KWEB", account_name="Chase",
                 action="sell", shares=50, price=28.11, trade_date=date(2026, 5, 18),
                 cost_basis_per_share=22.40)

    assert _sold_trade(session).cost_basis_source == "recorded"

"""Reading the trade ledger.

The `trades` table has no `user_id`. The only path from a trade to its
owner is `trades.lot_id -> lots.id -> lots.user_id`, so every query here
has to join through `lots`. A query that forgets to is not a subtle bug:
it returns every user's trades.

What makes it worth a dedicated test is that the failure is invisible
under one user. Every other fixture in this suite uses a single `u1`,
so a missing `where(Lot.user_id == ...)` passes all of them. Hence
`test_only_returns_the_requesting_users_trades` below, and the mutation
probe that deleting the predicate must turn it red.
"""

import pytest
from datetime import date, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine

from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction
from app.services.trades import list_trades


def _session() -> Session:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _add_lot(
    session: Session,
    user_id: str,
    account_name: str,
    ticker: str,
    status: LotStatus = LotStatus.active,
) -> Lot:
    """Create the account (if new) and a lot under it, and return the lot."""
    account = Account(user_id=user_id, name=account_name, tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(
        user_id=user_id,
        account_id=account.id,
        ticker=ticker,
        current_shares=10 if status is LotStatus.active else 0,
        avg_cost=100.0, avg_cost_source="markdown",
        status=status,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _add_trade(
    session: Session,
    lot: Lot,
    action: str = "buy",
    shares: float = 10,
    price: float = 100.0,
    fees: float = 0.0,
    trade_date: date = date(2026, 1, 1),
    note: str | None = None,
    created_at: datetime | None = None,
) -> Trade:
    trade = Trade(
        lot_id=lot.id,
        action=TradeAction(action),
        shares=shares,
        price=price,
        fees=fees,
        trade_date=trade_date,
        note=note,
    )
    if created_at is not None:
        trade.created_at = created_at
    session.add(trade)
    session.commit()
    session.refresh(trade)
    return trade


# --- user isolation ------------------------------------------------------


def test_only_returns_the_requesting_users_trades():
    """The one test standing between this endpoint and a cross-user leak.

    Deleting `where(Lot.user_id == user_id)` must turn this red. If it
    does not, the test is not testing isolation and needs rewriting --
    see the mutation probe in tasks.md 1.3.
    """
    session = _session()
    lot_a = _add_lot(session, "A", "Chase", "NVDA")
    lot_b = _add_lot(session, "B", "Fidelity", "TSLA")
    _add_trade(session, lot_a)
    _add_trade(session, lot_b)

    rows = list_trades(session, user_id="A")

    assert len(rows) == 1
    assert {row.ticker for row in rows} == {"NVDA"}
    assert all(row.account == "Chase" for row in rows)


# --- response shape ------------------------------------------------------


def test_row_carries_the_trade_and_its_resolved_lot():
    """ticker and account come from the join; a trade row has neither."""
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(
        session,
        lot,
        action="sell",
        shares=3,
        price=250.0,
        fees=1.5,
        trade_date=date(2026, 2, 14),
        note="trimmed",
    )

    row = list_trades(session, user_id="u1")[0]

    assert row.ticker == "NVDA"
    assert row.account == "Chase"
    assert row.action == "sell"
    assert row.shares == 3
    assert row.price == 250.0
    assert row.fees == 1.5
    assert row.trade_date == date(2026, 2, 14)
    assert row.note == "trimmed"
    assert row.id
    assert row.created_at is not None


def test_row_does_not_expose_lot_id():
    """No endpoint in this API hands out a lot UUID, and this is no exception.

    (ticker, account) already identifies a lot -- the UNIQUE constraint is
    on user_id/ticker/account_id -- so the id would add a field nobody can
    use.
    """
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot)

    row = list_trades(session, user_id="u1")[0]

    assert not hasattr(row, "lot_id")


def test_no_trades_returns_an_empty_list():
    """Empty, not None and not an exception -- callers map this to [] / 200."""
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")

    assert list_trades(session, user_id="u1") == []


def test_unknown_user_returns_an_empty_list():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot)

    assert list_trades(session, user_id="nobody") == []


# --- closed lots ---------------------------------------------------------


def test_trades_on_a_closed_lot_are_returned():
    """The sibling endpoint defaults the other way, so this needs saying.

    `GET /api/positions` hides closed lots because they contribute nothing
    to market value. A ledger is history: the position you exited is
    exactly the one you need at tax time.
    """
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "OLDPOS", status=LotStatus.closed)
    _add_trade(session, lot, action="buy", shares=10, trade_date=date(2025, 3, 1))
    _add_trade(session, lot, action="sell", shares=10, trade_date=date(2025, 8, 1))

    rows = list_trades(session, user_id="u1")

    assert len(rows) == 2
    assert {row.action for row in rows} == {"buy", "sell"}


# --- ordering ------------------------------------------------------------


def test_newest_trade_date_comes_first():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, trade_date=date(2025, 8, 1), note="middle")
    _add_trade(session, lot, trade_date=date(2026, 1, 1), note="newest")
    _add_trade(session, lot, trade_date=date(2025, 3, 1), note="oldest")

    rows = list_trades(session, user_id="u1")

    assert [row.note for row in rows] == ["newest", "middle", "oldest"]


def test_same_day_trades_break_the_tie_on_created_at():
    """Without a second sort key these three come back in whatever order
    the database feels like, and `realized-pnl` replaying them would drift
    between runs."""
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    same_day = date(2026, 1, 1)
    _add_trade(
        session, lot, trade_date=same_day, note="first",
        created_at=datetime(2026, 1, 1, 9, 30),
    )
    _add_trade(
        session, lot, trade_date=same_day, note="third",
        created_at=datetime(2026, 1, 1, 15, 45),
    )
    _add_trade(
        session, lot, trade_date=same_day, note="second",
        created_at=datetime(2026, 1, 1, 11, 0),
    )

    rows = list_trades(session, user_id="u1")

    assert [row.note for row in rows] == ["third", "second", "first"]


def test_repeated_calls_return_the_same_order():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    for hour in (9, 10, 11, 12):
        _add_trade(
            session, lot, trade_date=date(2026, 1, 1), note=f"t{hour}",
            created_at=datetime(2026, 1, 1, hour, 0),
        )

    first = [row.id for row in list_trades(session, user_id="u1")]
    second = [row.id for row in list_trades(session, user_id="u1")]

    assert first == second


# --- amounts -------------------------------------------------------------


def test_buy_adds_the_fee_to_the_net():
    """Buying costs you the fee on top of what the shares cost."""
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="buy", shares=100, price=50.0, fees=5.0)

    row = list_trades(session, user_id="u1")[0]

    assert row.gross_amount == 5000.0
    assert row.net_amount == 5005.0


def test_sell_subtracts_the_fee_from_the_net():
    """Selling nets you the fee less than what the shares fetched.

    The positivity assertion is the point of the second half: these are
    magnitudes, not signed cash flows. If net_amount carried a sign,
    summing a column of them would look like a net cash position, which
    it is not -- direction lives in `action`.
    """
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="sell", shares=100, price=60.0, fees=5.0)

    row = list_trades(session, user_id="u1")[0]

    assert row.gross_amount == 6000.0
    assert row.net_amount == 5995.0
    assert row.net_amount > 0


def test_zero_fee_makes_gross_and_net_agree():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="buy", shares=7, price=13.0, fees=0.0)

    row = list_trades(session, user_id="u1")[0]

    assert row.gross_amount == row.net_amount == 91.0


# --- filtering by ticker and account -------------------------------------


def test_ticker_filter_spans_every_account_holding_it():
    """Filtering is not addressing.

    PATCH /api/positions/{ticker} answers 400 when a ticker sits in two
    accounts, because writing has to land on one lot and the ambiguity is
    an error. Here it is a filter: two accounts holding KWEB is a normal
    thing to ask about, and the answer is both.
    """
    session = _session()
    chase = _add_lot(session, "u1", "Chase", "KWEB")
    fidelity = _add_lot(session, "u1", "Fidelity", "KWEB")
    _add_trade(session, chase, note="chase-side")
    _add_trade(session, fidelity, note="fidelity-side")

    rows = list_trades(session, user_id="u1", ticker="KWEB")

    assert len(rows) == 2
    assert {row.account for row in rows} == {"Chase", "Fidelity"}


def test_account_filter_narrows_to_one_account():
    session = _session()
    chase = _add_lot(session, "u1", "Chase", "KWEB")
    fidelity = _add_lot(session, "u1", "Fidelity", "KWEB")
    _add_trade(session, chase)
    _add_trade(session, fidelity)

    rows = list_trades(session, user_id="u1", account_name="Fidelity")

    assert len(rows) == 1
    assert rows[0].account == "Fidelity"


def test_unknown_account_returns_empty_not_an_error():
    """Same as list_positions: an account filter that matches nothing is a
    filter that matched nothing. record_trade answers 400 for an unknown
    account because it has to write into it."""
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot)

    assert list_trades(session, user_id="u1", account_name="NoSuchAccount") == []


def test_ticker_and_account_combine():
    session = _session()
    chase = _add_lot(session, "u1", "Chase", "KWEB")
    fidelity = _add_lot(session, "u1", "Fidelity", "KWEB")
    chase_nvda = _add_lot(session, "u1", "Chase2", "NVDA")
    _add_trade(session, chase, note="want-this")
    _add_trade(session, fidelity)
    _add_trade(session, chase_nvda)

    rows = list_trades(session, user_id="u1", ticker="KWEB", account_name="Chase")

    assert [row.note for row in rows] == ["want-this"]


def test_filters_do_not_open_a_path_around_user_isolation():
    """A filter narrows what the owner can see; it never widens it."""
    session = _session()
    lot_a = _add_lot(session, "A", "Chase", "NVDA")
    lot_b = _add_lot(session, "B", "Fidelity", "TSLA")
    _add_trade(session, lot_a)
    _add_trade(session, lot_b)

    assert list_trades(session, user_id="A", ticker="TSLA") == []
    assert list_trades(session, user_id="A", account_name="Fidelity") == []


# --- filtering by date range ---------------------------------------------


def _quarter_session() -> Session:
    """One trade on each quarter boundary, plus one either side of it."""
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    for day, note in [
        (date(2025, 12, 31), "before"),
        (date(2026, 1, 1), "start"),
        (date(2026, 2, 15), "middle"),
        (date(2026, 3, 31), "end"),
        (date(2026, 4, 1), "after"),
    ]:
        _add_trade(session, lot, trade_date=day, note=note)
    return session


def test_date_range_includes_both_endpoints():
    """Both ends closed -- a trade dated exactly on `to` is in the range.

    The alternative reading (half-open) silently drops the last day, and
    a quarter's worth of trades comes back one short with nothing to
    indicate it.
    """
    session = _quarter_session()

    notes = [row.note for row in list_trades(
        session, user_id="u1", date_from="2026-01-01", date_to="2026-03-31"
    )]

    assert notes == ["end", "middle", "start"]


def test_only_from_takes_everything_after():
    session = _quarter_session()

    notes = [row.note for row in list_trades(session, user_id="u1", date_from="2026-03-31")]

    assert notes == ["after", "end"]


def test_only_to_takes_everything_before():
    session = _quarter_session()

    notes = [row.note for row in list_trades(session, user_id="u1", date_to="2026-01-01")]

    assert notes == ["start", "before"]


def test_unparseable_date_raises_value_error():
    """ValueError, so the route can answer 400.

    Typing these parameters as `date` would have Pydantic reject them
    before the handler runs and answer 422 with its own error shape,
    which is not the contract this API keeps.
    """
    session = _quarter_session()

    with pytest.raises(ValueError):
        list_trades(session, user_id="u1", date_from="not-a-date")

    with pytest.raises(ValueError):
        list_trades(session, user_id="u1", date_to="2026-13-45")


def test_inverted_range_raises_rather_than_returning_nothing():
    """An empty list would read as "you made no trades that quarter".

    The likely cause is the two parameters being swapped, and a caller
    who gets [] has no way to tell that apart from a genuinely quiet
    quarter.
    """
    session = _quarter_session()

    with pytest.raises(ValueError) as exc_info:
        list_trades(session, user_id="u1", date_from="2026-06-01", date_to="2026-01-01")

    assert "2026-06-01" in str(exc_info.value)
    assert "2026-01-01" in str(exc_info.value)


def test_equal_from_and_to_is_a_valid_single_day():
    """The boundary next to the inverted case: from == to is one day, not
    an error."""
    session = _quarter_session()

    notes = [row.note for row in list_trades(
        session, user_id="u1", date_from="2026-02-15", date_to="2026-02-15"
    )]

    assert notes == ["middle"]


def test_date_range_does_not_open_a_path_around_user_isolation():
    session = _session()
    lot_a = _add_lot(session, "A", "Chase", "NVDA")
    lot_b = _add_lot(session, "B", "Fidelity", "TSLA")
    _add_trade(session, lot_a, trade_date=date(2026, 1, 1))
    _add_trade(session, lot_b, trade_date=date(2026, 1, 1))

    rows = list_trades(session, user_id="A", date_from="2026-01-01", date_to="2026-01-01")

    assert len(rows) == 1
    assert rows[0].ticker == "NVDA"


# --- the cost-basis column ------------------------------------------------
#
# NULL is the representation of "this trade has no cost record" -- the 128
# rows imported from markdown keep it, and nothing backfills them. A
# backfilled 0 would be exactly the fake number the write path is being
# taught to refuse: cost basis zero makes realised P&L equal the whole
# proceeds, which renders as a large green gain with nothing to flag it.


def test_a_trade_carries_a_nullable_cost_basis_column():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _add_trade(session, lot)

    session.refresh(trade)
    assert trade.cost_basis_per_share is None


def test_the_column_accepts_a_value_and_reads_it_back():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _add_trade(session, lot)

    trade.cost_basis_per_share = 33.87
    trade.cost_basis_source = "imported"
    session.add(trade)
    session.commit()
    session.refresh(trade)
    assert trade.cost_basis_per_share == 33.87


# --- realised P&L, derived not stored ------------------------------------
#
# The stored fact is the cost basis; the money is computed on read, the
# same way gross_amount and net_amount are. Storing the result instead
# would freeze the fee convention into the data, and changing it later
# would mean rewriting history.
#
# The convention has to match the unrealised figures already on the
# positions page: avg_cost and PositionOut.cost_basis both exclude fees,
# so the cost side here excludes them too and the sale's fees come off the
# proceeds. A buy's fees cannot be apportioned back per share, and
# inventing a number to spread would be worse than leaving it out.


def _one_out(session):
    return list_trades(session, "u1")[0]


def test_realised_pnl_is_proceeds_minus_cost():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _add_trade(session, lot, action="sell", shares=20, price=150.0, fees=0.0)
    trade.cost_basis_per_share = 60.0
    trade.cost_basis_source = "recorded"
    session.add(trade)
    session.commit()

    row = _one_out(session)
    assert row.cost_basis_per_share == 60.0
    assert row.realized_pnl == 1800.0


def test_the_sale_fee_comes_off_the_proceeds_not_out_of_the_cost():
    # With fees=0 a formula that subtracts them on the wrong side gives
    # the identical answer, so this case is what actually pins the
    # convention down. 20*150 - 10 - 20*60 = 1790.
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _add_trade(session, lot, action="sell", shares=20, price=150.0, fees=10.0)
    trade.cost_basis_per_share = 60.0
    trade.cost_basis_source = "recorded"
    session.add(trade)
    session.commit()

    assert _one_out(session).realized_pnl == 1790.0


def test_no_cost_record_means_no_realised_figure():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="sell", shares=20, price=150.0)

    row = _one_out(session)
    # None, not 0. "This sale has no cost record" and "this sale broke
    # even" are different facts and must not render alike.
    assert row.cost_basis_per_share is None
    assert row.realized_pnl is None


def test_a_buy_has_neither_figure():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="buy", shares=20, price=150.0)

    row = _one_out(session)
    assert row.cost_basis_per_share is None
    assert row.realized_pnl is None


# --- where each cost basis came from ------------------------------------
#
# After the backfill this column holds figures of four different
# reliabilities at once: one recorded as the sale happened, two derived
# from the ledger, one estimated by un-winding, and six taken from the
# broker's own file -- which uses FIFO, not the average cost this app
# computes. Without a marker they are indistinguishable, and the estimate
# is the one you need to find first when a total fails to reconcile.


def test_a_trade_carries_a_nullable_cost_basis_source():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _add_trade(session, lot)

    session.refresh(trade)
    assert trade.cost_basis_source is None


def _insert_raw(session, lot, **over):
    """Insert straight through SQLAlchemy, bypassing record_trade.

    The constraints below have to hold on this path specifically: the
    import script writes lots and trades directly, and that is how twelve
    lots with avg_cost = 0 got into the database. A service-layer guard
    would not have covered it.
    """
    trade = Trade(
        lot_id=lot.id, action=TradeAction.sell, shares=1, price=10.0,
        fees=0, trade_date=date(2026, 1, 1), **over,
    )
    session.add(trade)
    session.commit()
    return trade


def test_an_unknown_source_is_rejected():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    with pytest.raises(IntegrityError):
        _insert_raw(session, lot, cost_basis_per_share=60.0, cost_basis_source="guessed")


def test_a_basis_without_a_source_is_rejected():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    with pytest.raises(IntegrityError):
        _insert_raw(session, lot, cost_basis_per_share=60.0, cost_basis_source=None)


def test_a_source_without_a_basis_is_rejected():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    with pytest.raises(IntegrityError):
        _insert_raw(session, lot, cost_basis_per_share=None, cost_basis_source="replayed")


def test_both_empty_is_allowed():
    # Without this the constraint could be written as two NOT NULLs and
    # still pass the three above -- while making every historical row and
    # every buy illegal.
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    trade = _insert_raw(session, lot)
    session.refresh(trade)
    assert trade.cost_basis_per_share is None
    assert trade.cost_basis_source is None

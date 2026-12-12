"""Setting stop / target1 / target2 on a position.

The delicate part is partial update. `null` cannot mean "leave this alone",
because these fields already use `null` to mean "not set" -- and 0 is a real
value distinct from unset (a stop at $0 is an instruction, not an absence).
So the rule is: a field absent from the request keeps its value, a field
present and null is cleared.
"""

import math
from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.market_calendar import market_today
from app.models import Account, Lot, LotStatus, TaxType
from app.services.positions import find_active_lot, set_position_targets
from app.services.prices import upsert_prices


def _session_with(*lots: tuple[str, str, LotStatus]) -> Session:
    """Build a session from (account_name, ticker, status) triples."""
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    accounts: dict[str, Account] = {}
    for account_name, ticker, status in lots:
        if account_name not in accounts:
            account = Account(user_id="u1", name=account_name, tax_type=TaxType.taxable)
            session.add(account)
            session.commit()
            session.refresh(account)
            accounts[account_name] = account
        session.add(
            Lot(
                user_id="u1",
                account_id=accounts[account_name].id,
                ticker=ticker,
                current_shares=10 if status is LotStatus.active else 0,
                avg_cost=100.0, avg_cost_source="markdown",
                status=status,
            )
        )
    session.commit()
    upsert_prices(session, [(t, market_today(), 150.0) for _, t, _ in lots])
    return session


def _lot(session: Session, ticker: str, account_name: str | None = None) -> Lot:
    query = select(Lot).where(Lot.ticker == ticker)
    if account_name:
        query = (
            select(Lot)
            .join(Account, Lot.account_id == Account.id)
            .where(Lot.ticker == ticker, Account.name == account_name)
        )
    return session.exec(query).first()


# --- lot lookup ---------------------------------------------------------


def test_find_active_lot_returns_the_only_match():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    lot, account = find_active_lot(session, user_id="u1", ticker="NVDA")
    assert lot.ticker == "NVDA"
    assert account.name == "Chase"


def test_find_active_lot_raises_when_ambiguous():
    """Same rule the read path uses -- deliberately shared, not duplicated.

    If the write path grew its own copy of this check, the two could drift
    into "reads report ambiguity, writes silently pick the first one".
    """
    session = _session_with(
        ("Chase", "KWEB", LotStatus.active),
        ("Fidelity", "KWEB", LotStatus.active),
    )
    with pytest.raises(ValueError) as exc_info:
        find_active_lot(session, user_id="u1", ticker="KWEB")
    message = str(exc_info.value)
    assert "Chase" in message
    assert "Fidelity" in message


def test_find_active_lot_disambiguates_by_account():
    session = _session_with(
        ("Chase", "KWEB", LotStatus.active),
        ("Fidelity", "KWEB", LotStatus.active),
    )
    lot, account = find_active_lot(session, user_id="u1", ticker="KWEB", account_name="Fidelity")
    assert account.name == "Fidelity"


def test_find_active_lot_returns_none_for_closed_only():
    session = _session_with(("Chase", "OLDPOS", LotStatus.closed))
    assert find_active_lot(session, user_id="u1", ticker="OLDPOS") is None


def test_find_active_lot_returns_none_when_absent():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    assert find_active_lot(session, user_id="u1", ticker="AAPL") is None


# --- writing targets ----------------------------------------------------


def test_set_stop_writes_it_and_returns_the_position():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    position = set_position_targets(session, user_id="u1", ticker="NVDA", stop=95.0)

    assert position.stop == 95.0
    assert _lot(session, "NVDA").stop == 95.0


def test_omitted_fields_keep_their_values():
    """The central rule: only what you send changes."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, target1=120.0, target2=150.0
    )

    position = set_position_targets(session, user_id="u1", ticker="NVDA", stop=95.0)

    assert position.stop == 95.0
    assert position.target1 == 120.0
    assert position.target2 == 150.0


def test_explicit_none_clears_only_that_field():
    """Clearing has to be expressible, which is why null cannot mean 'skip'."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, target1=120.0, target2=150.0
    )

    position = set_position_targets(session, user_id="u1", ticker="NVDA", stop=None)

    assert position.stop is None
    assert position.target1 == 120.0
    assert position.target2 == 150.0


def test_zero_is_stored_as_zero_not_as_unset():
    """0 and unset are different instructions and must stay distinguishable."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    position = set_position_targets(session, user_id="u1", ticker="NVDA", stop=0)

    assert position.stop == 0
    assert position.stop is not None
    assert _lot(session, "NVDA").stop == 0


def test_sending_nothing_changes_nothing():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, target1=120.0, target2=150.0
    )

    position = set_position_targets(session, user_id="u1", ticker="NVDA")

    assert (position.stop, position.target1, position.target2) == (90.0, 120.0, 150.0)


# --- validation ---------------------------------------------------------


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf"), float("-inf")])
def test_non_positive_or_non_finite_is_rejected_without_writing(bad):
    """NaN is the interesting one: `nan > 0` is False, so a naive positivity
    check lets it through, and it then poisons every later comparison."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(session, user_id="u1", ticker="NVDA", stop=90.0)

    with pytest.raises(ValueError):
        set_position_targets(session, user_id="u1", ticker="NVDA", stop=bad)

    stored = _lot(session, "NVDA").stop
    assert stored == 90.0, "the rejected write must not have touched the field"
    assert math.isfinite(stored)


def test_one_bad_field_rejects_the_whole_request():
    """Validation runs before any write, so nothing is half-applied."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    with pytest.raises(ValueError):
        set_position_targets(session, user_id="u1", ticker="NVDA", stop=95.0, target1=-1.0)

    lot = _lot(session, "NVDA")
    assert lot.stop is None, "the valid field must not have been written either"
    assert lot.target1 is None


def test_stop_above_target_is_allowed():
    """These are the owner's plans, not constraints for the server to police.

    The current price moves anyway, so any relative check would be true today
    and false tomorrow.
    """
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    position = set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=200.0, target1=100.0
    )
    assert position.stop == 200.0
    assert position.target1 == 100.0


def test_writing_to_a_ticker_without_an_active_lot_returns_none():
    session = _session_with(("Chase", "OLDPOS", LotStatus.closed))
    assert set_position_targets(session, user_id="u1", ticker="OLDPOS", stop=95.0) is None


def test_unknown_field_name_is_rejected():
    """Guards against a typo'd keyword silently doing nothing.

    set_position_targets takes **targets to express "which fields were
    provided", which would otherwise swallow `stpo=95` without complaint --
    the caller would see a 200 and no change.
    """
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    with pytest.raises(ValueError) as exc_info:
        set_position_targets(session, user_id="u1", ticker="NVDA", stpo=95.0)

    message = str(exc_info.value)
    assert "stpo" in message
    assert "stop" in message, "the error should say what was expected"
    assert _lot(session, "NVDA").stop is None


# --- a level and whether it is resting at the broker ---------------------


def test_setting_a_level_without_a_state_records_unknown():
    """Not `planned`. The caller named a level and said nothing about an
    order; recording a plan would assert something they never said, and the
    page would then show that assertion as fact."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    set_position_targets(session, user_id="u1", ticker="NVDA", stop=95.0)

    assert _lot(session, "NVDA").stop_order == "unknown"


def test_clearing_a_level_clears_its_state():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=95.0, stop_order="live"
    )

    set_position_targets(session, user_id="u1", ticker="NVDA", stop=None)

    lot = _lot(session, "NVDA")
    assert lot.stop is None
    assert lot.stop_order is None


def test_a_supplied_state_is_kept():
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=23.0, stop_order="live"
    )

    assert _lot(session, "NVDA").stop_order == "live"


def test_changing_a_live_level_without_a_state_drops_back_to_unknown():
    """The broker is holding 90. Editing the ledger to 95 does not move
    that order, so "95 is live" is a false statement -- and the page shows
    it as fact. "Omitted means unchanged" governs fields the caller did
    not mention; they did mention this level, and the state belongs to it.
    """
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, stop_order="live"
    )

    set_position_targets(session, user_id="u1", ticker="NVDA", stop=95.0)

    assert _lot(session, "NVDA").stop_order == "unknown"


def test_restating_the_same_level_keeps_its_state():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, stop_order="live"
    )

    set_position_targets(session, user_id="u1", ticker="NVDA", stop=90.0)

    assert _lot(session, "NVDA").stop_order == "live"


def test_a_state_without_a_level_is_a_value_error_not_a_database_error():
    """The router turns ValueError into 400 and lets anything else become a
    500. A pairing violation is a bad request, not a server fault -- and on
    MCP a 500 is a failure the model cannot act on."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    with pytest.raises(ValueError):
        set_position_targets(session, user_id="u1", ticker="NVDA", stop_order="live")


def test_clearing_a_state_while_keeping_its_level_is_a_value_error():
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(session, user_id="u1", ticker="NVDA", stop=90.0)

    with pytest.raises(ValueError):
        set_position_targets(
            session, user_id="u1", ticker="NVDA", stop=90.0, stop_order=None
        )


def test_a_state_supplied_alongside_a_cleared_level_is_refused():
    """Dropping it silently is the shape extra="forbid" exists to prevent:
    the caller is told it worked and their instruction vanished."""
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, stop_order="live"
    )

    with pytest.raises(ValueError):
        set_position_targets(
            session, user_id="u1", ticker="NVDA", stop=None, stop_order="live"
        )


def test_an_unreadable_order_date_is_a_value_error_not_a_database_error():
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    with pytest.raises(ValueError):
        set_position_targets(
            session, user_id="u1", ticker="NVDA", stop=90.0, order_as_of="not-a-date"
        )


def test_an_order_date_is_accepted_as_an_iso_string():
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    set_position_targets(
        session, user_id="u1", ticker="NVDA", stop=90.0, order_as_of="2026-10-17"
    )

    assert _lot(session, "NVDA").order_as_of == date(2026, 10, 17)


# --- the states and the date cross the service boundary -----------------


def test_position_out_carries_each_level_state_and_the_order_date():
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    position = set_position_targets(
        session, user_id="u1", ticker="NVDA",
        stop=23.0, stop_order="live",
        target1=26.9, target1_order="planned",
        order_as_of="2026-10-17",
    )

    assert position.stop_order == "live"
    assert position.target1_order == "planned"
    assert position.target2_order is None
    assert position.order_as_of == date(2026, 10, 17)


def test_one_call_sets_a_level_its_state_and_the_date():
    session = _session_with(("Chase", "NVDA", LotStatus.active))

    set_position_targets(
        session, user_id="u1", ticker="NVDA",
        stop=23.0, stop_order="live", order_as_of="2026-10-17",
    )

    lot = _lot(session, "NVDA")
    assert (lot.stop, lot.stop_order, lot.order_as_of) == (
        23.0, "live", date(2026, 10, 17),
    )


def test_touching_one_level_leaves_another_levels_state_alone():
    """The partial-update rule, measured ACROSS levels.

    Within one level the state follows its value -- re-pricing a live stop
    drops it to unknown, because the broker's order did not move. Between
    levels nothing is shared, so changing the stop must not disturb what
    was said about target1.
    """
    session = _session_with(("Chase", "NVDA", LotStatus.active))
    set_position_targets(
        session, user_id="u1", ticker="NVDA",
        target1=26.9, target1_order="live",
    )

    set_position_targets(session, user_id="u1", ticker="NVDA", stop=23.0)

    lot = _lot(session, "NVDA")
    assert lot.target1_order == "live"
    assert lot.stop_order == "unknown"

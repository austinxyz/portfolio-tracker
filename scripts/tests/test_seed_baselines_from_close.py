"""Filling a missing year-start mark from the closing price.

Seventeen lots in production hold shares at the start of the year with no
recorded mark, across five accounts. The share count is derivable — it is
what the lot holds now, less what this year's trades account for — so the
only thing missing is a price, and the market has one.

Three things this must not become:

  * a silent fallback. Reaching out to an external source to paper over a
    gap, by default, produces output indistinguishable from "the data was
    complete". The refusal is the feature; the fill is an explicit request.

  * a lie about provenance. The twelve existing marks were copied off
    year-end statements. These come from a price feed. Both are defensible
    and they are not the same thing, and `source` exists precisely so that
    question stays answerable.

  * a fetch that fails soft. A delisted ticker or an empty response must
    name itself and stop, not resolve to zero — a zero mark reports the
    position's entire value as this year's gain.

The fetch is mocked here. This project's testing rule is that no test makes
a real network call.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, AnnualBaseline, Lot, LotStatus, TaxType, Trade, TradeAction

import seed_annual_baselines as mod
from seed_annual_baselines import BaselineUnusable, seed_baselines

USER = "user-under-test"
JAN1 = date(2026, 1, 1)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="Chase", tax_type=TaxType.taxable):
    a = Account(user_id=USER, name=name, tax_type=tax_type)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker, **kw):
    # A cost with no stated origin cannot be stored (0010 pairs the two),
    # and these fixtures predate the column, so they are markdown-era values.
    if kw.get("avg_cost") is not None:
        kw.setdefault("avg_cost_source", "markdown")
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker, **kw)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _trade(session, lot, action, shares, price, day):
    session.add(Trade(lot_id=lot.id, action=TradeAction(action), shares=shares,
                      price=price, trade_date=date.fromisoformat(day)))
    session.commit()


def _unmarked(session, ticker="ARKG", holds=10.6074, bought=10.0):
    """ARKG | Chase in production: every trade this year, yet holding more
    than they account for. The difference was there on Jan 1."""
    acct = _account(session)
    lot = _lot(session, acct, ticker, current_shares=holds, avg_cost=30.0)
    _trade(session, lot, "buy", bought, 30.0, "2026-02-01")
    return lot


def _marked(session, ticker="EBAY"):
    acct = _account(session, name="E*TRADE")
    lot = _lot(session, acct, ticker, opening_shares=3150,
               opening_cost_per_share=87.10, opening_date=JAN1,
               current_shares=3150, avg_cost=87.10)
    return lot


class TestFillingIsOptIn:
    def test_without_the_flag_a_missing_mark_still_refuses(self, session, monkeypatch):
        # The refusal is the feature. A script that quietly goes and fetches
        # a price produces the same output as one that had nothing to fetch.
        called = []
        monkeypatch.setattr(mod, "fetch_closes_on",
                            lambda tickers, on: called.append(tickers) or {})
        _unmarked(session)
        with pytest.raises(BaselineUnusable, match="ARKG"):
            seed_baselines(session, user_id=USER, as_of=JAN1, out=lambda _: None)
        assert called == [], "no price should have been fetched"

    def test_with_the_flag_the_mark_is_filled_from_the_close(self, session, monkeypatch):
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {"ARKG": 25.5})
        _unmarked(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                       fill_from_close=True, out=lambda _: None)
        session.expire_all()
        row = session.exec(select(AnnualBaseline)).one()
        assert row.price_per_share == pytest.approx(25.5)
        # Shares from the ledger, never from the feed.
        assert row.shares == pytest.approx(0.6074)

    def test_a_filled_mark_says_where_the_price_came_from(self, session, monkeypatch):
        # Not jan1_statement. Those twelve were copied off year-end
        # statements; this one came from a price feed, and `source` is what
        # keeps the difference answerable later.
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {"ARKG": 25.5})
        _unmarked(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                       fill_from_close=True, out=lambda _: None)
        session.expire_all()
        assert session.exec(select(AnnualBaseline)).one().source == "derived_close"


class TestARecordedMarkWins:
    def test_a_lot_with_its_own_mark_is_not_overwritten_by_the_feed(self, session, monkeypatch):
        # The statement figure is the better source; the feed is the
        # fallback. Fetching over the top would quietly replace the
        # reconciliation origin with an approximation of it.
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {"EBAY": 99.99})
        _marked(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                       fill_from_close=True, out=lambda _: None)
        session.expire_all()
        row = session.exec(select(AnnualBaseline)).one()
        assert row.price_per_share == pytest.approx(87.10)
        assert row.source == "jan1_statement"


class TestAFailedFetchStops:
    def test_a_ticker_the_feed_has_no_price_for_is_refused_by_name(self, session, monkeypatch):
        # Zero would be a usable-looking mark that reports the position's
        # whole value as this year's gain.
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {})
        _unmarked(session)
        with pytest.raises(BaselineUnusable, match="ARKG"):
            seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                           fill_from_close=True, out=lambda _: None)
        session.expire_all()
        assert session.exec(select(AnnualBaseline)).all() == []

    def test_a_fetch_that_raises_is_refused_rather_than_swallowed(self, session, monkeypatch):
        def boom(tickers, on):
            raise RuntimeError("network")

        monkeypatch.setattr(mod, "fetch_closes_on", boom)
        _unmarked(session)
        with pytest.raises(BaselineUnusable, match="ARKG"):
            seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                           fill_from_close=True, out=lambda _: None)

    def test_a_non_positive_close_is_refused(self, session, monkeypatch):
        # The database CHECK would catch it, but only at flush time and with
        # a message about a constraint rather than about a ticker.
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {"ARKG": 0.0})
        _unmarked(session)
        with pytest.raises(BaselineUnusable, match="ARKG"):
            seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                           fill_from_close=True, out=lambda _: None)


class TestTheReportSaysWhichIsWhich:
    def test_filled_rows_are_listed_apart_from_recorded_ones(self, session, monkeypatch):
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {"ARKG": 25.5})
        _unmarked(session)
        _marked(session)
        printed = []
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                       fill_from_close=True, out=printed.append)
        text = "\n".join(printed)
        assert "derived_close" in text and "ARKG" in text
        assert "jan1_statement" in text and "EBAY" in text


class TestAnAlreadySeededLotNeedsNoPrice:
    """The fetch list skips lots that already have a baseline, so the price
    check must skip them too.

    In production ARKG | Chase has a baseline and no close available from
    the feed, and the mismatch made it refuse the entire run -- taking down
    the seeding of seven newly created lots it had nothing to do with. The
    two tests below are a pair: the first is the regression, the second is
    the control that keeps the first honest (a seeder that skipped the
    price check for EVERY lot would pass the first alone).
    """

    def test_a_lot_with_a_baseline_does_not_need_a_fetched_close(
        self, session, monkeypatch
    ):
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {})
        lot = _unmarked(session)
        session.add(
            AnnualBaseline(
                user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                shares=0.6074, price_per_share=25.5, source="derived_close",
            )
        )
        session.commit()

        plan = seed_baselines(
            session, user_id=USER, as_of=JAN1, write=True,
            fill_from_close=True, out=lambda _: None,
        )

        assert any("ARKG" in line for line in plan.already_present)
        assert plan.filled_from_close == []
        session.expire_all()
        kept = session.exec(select(AnnualBaseline)).one()
        assert kept.price_per_share == pytest.approx(25.5)

    def test_a_lot_without_one_still_refuses_when_the_price_is_missing(
        self, session, monkeypatch
    ):
        monkeypatch.setattr(mod, "fetch_closes_on", lambda tickers, on: {})
        _unmarked(session)
        with pytest.raises(BaselineUnusable, match="ARKG"):
            seed_baselines(
                session, user_id=USER, as_of=JAN1, write=True,
                fill_from_close=True, out=lambda _: None,
            )

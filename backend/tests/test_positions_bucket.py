"""The bucket a position belongs to, as the read path reports it.

`null` for an unclassified ticker, never a string. Downstream excludes
those positions from every bucket total, and a value like "other" would
make one look like an ordinary bucket -- the same rule this capability
already applies to a missing cost, which is reported as None rather than
as zero.

The bucket is keyed on the ticker, so two accounts holding the same
security report the same bucket. That is guaranteed by the primary key
rather than by this test; the test exists because the READ path could
still manage to disagree with itself.
"""

from datetime import date

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from app.market_calendar import market_today
from app.models import Account, Lot, Price, TaxType, TickerBucket
from app.services.positions import list_positions
from app.services.prices import upsert_prices

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="Roth A"):
    a = Account(user_id=USER, name=name, tax_type=TaxType.taxable)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker, shares=10.0):
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker,
              current_shares=shares, avg_cost=10.0, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    # Priced, like the neighbouring statement-count test seeds its lots. An
    # unpriced ticker takes a per-lot fallback inside _to_position_out that
    # predates this change, and leaving it in would make this test red for
    # something it is not about.
    upsert_prices(session, [(ticker, market_today(), 20.0)])
    return lot


def by_ticker(rows):
    return {(r.ticker, r.account): r.bucket for r in rows}


class TestThePositionCarriesItsBucket:
    def test_a_classified_ticker_reports_its_bucket(self, session):
        acct = _account(session)
        _lot(session, acct, "KWEB")
        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.commit()

        rows = list_positions(session, user_id=USER)

        assert by_ticker(rows) == {("KWEB", "Roth A"): "china"}

    def test_an_unclassified_ticker_reports_none_not_a_string(self, session):
        # Not "other", not "未分类", not "". Downstream sums the seven
        # buckets and shows the rest on their own line; a string here would
        # quietly become an eighth bucket.
        acct = _account(session)
        _lot(session, acct, "RKLB")

        rows = list_positions(session, user_id=USER)

        assert rows[0].bucket is None

    def test_the_same_ticker_in_two_accounts_reports_one_bucket(self, session):
        a = _account(session, "Roth A")
        b = _account(session, "Roth B")
        _lot(session, a, "KWEB")
        _lot(session, b, "KWEB")
        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.commit()

        rows = list_positions(session, user_id=USER)

        assert by_ticker(rows) == {
            ("KWEB", "Roth A"): "china", ("KWEB", "Roth B"): "china",
        }


class TestItDoesNotQueryPerLot:
    def test_the_statement_count_does_not_grow_with_the_number_of_lots(self, session):
        # Counted, not timed. On sqlite and on localhost a per-lot SELECT
        # costs nothing measurable, which is exactly how the last N+1 in
        # this file survived until it met a hosted database.
        acct = _account(session)
        for i in range(3):
            _lot(session, acct, f"AAA{i}")
        counts = []

        engine = session.get_bind()

        def count(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().lower().startswith("select"):
                counts.append(statement)

        event.listen(engine, "before_cursor_execute", count)
        try:
            list_positions(session, user_id=USER)
            few = len(counts)
            counts.clear()
            for i in range(3, 12):
                _lot(session, acct, f"AAA{i}")
            counts.clear()
            list_positions(session, user_id=USER)
            many = len(counts)
        finally:
            event.remove(engine, "before_cursor_execute", count)

        assert few == many, f"{few} selects for 3 lots, {many} for 12"

"""Which bucket a ticker belongs to, enforced by the database.

A bucket is a property of the TICKER, not of the lot. Six tickers are held
in two accounts each on production (KWEB, TQQQ, VT, AVGO, MCHI, PLTR), and
their bucket is necessarily the same in both. Storing it per lot would make
"the same ticker in two buckets" a representable state with nothing to stop
it -- so the ticker is the primary key and that state cannot be written
down at all.

`lots.stock_type` was the column originally planned for this. It has been
NULL for every row since the schema was created, is referenced in exactly
two places (its own declaration and the CREATE TABLE), and is dropped by
0012 -- a column whose name looks like it should hold the bucket is an
invitation to recreate the inconsistency this design removes.

Asserted against a real session rather than read off the model: the
constraints are declared twice (here and in 0012) and only the database
enforces either declaration.
"""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import TickerBucket


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


class TestOneTickerOneBucket:
    def test_a_second_row_for_the_same_ticker_is_refused(self, session):
        # The state the whole design removes: KWEB in 中国 in one account and
        # in 蓝筹 in another, with a pie chart happy to draw both.
        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.commit()

        session.add(TickerBucket(ticker="KWEB", bucket="blue_chip"))
        with pytest.raises(IntegrityError):
            session.commit()


class TestTheSevenBuckets:
    """The vocabulary, and why it is ASCII rather than the display names.

    Slugs match every other CHECK-constrained column in this schema
    (`taxable`, `markdown`, `broker_sheet`, `computed_holdings`). They also
    go into a URL and into an MCP tool argument, and one of the display
    names is 小盘/投机 -- a slash that would have to be escaped in the query
    string for no gain. The Chinese names live in the frontend.
    """

    BUCKETS = ["broad", "blue_chip", "thematic", "speculative",
               "locked", "china", "leveraged"]

    def test_an_eighth_bucket_is_refused(self, session):
        session.add(TickerBucket(ticker="ZZZZ", bucket="other"))
        with pytest.raises(IntegrityError):
            session.commit()

    def test_all_seven_are_accepted(self, session):
        for i, bucket in enumerate(self.BUCKETS):
            session.add(TickerBucket(ticker=f"T{i}", bucket=bucket))
        session.commit()

        stored = {b.bucket for b in session.exec(select(TickerBucket)).all()}
        assert stored == set(self.BUCKETS)


class TestTickersAreStoredUpper:
    def test_lowercase_updates_the_same_row(self, session):
        # Without this the table grows a second row for the same security
        # and the primary key stops meaning what it was chosen to mean.
        # Normalising at the write path rather than at every read keeps the
        # invariant in one place.
        from app.services.buckets import set_ticker_bucket

        set_ticker_bucket(session, ticker="KWEB", bucket="china")
        set_ticker_bucket(session, ticker="kweb", bucket="blue_chip")

        rows = session.exec(select(TickerBucket)).all()
        assert len(rows) == 1
        assert rows[0].ticker == "KWEB"
        assert rows[0].bucket == "blue_chip"

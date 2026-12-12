"""Which bucket a ticker belongs to.

The table is a dictionary from ticker to bucket, not a mirror of the
holdings: a row may name a security nothing is held in yet. Such a row
contributes to no total, and being able to write it is what "classify it
before I buy it" needs.
"""

from typing import Optional

from sqlmodel import Session, select

from app.models import TickerBucket

#: The seven, as stored. The display names are Chinese and live in the
#: frontend -- these go into a CHECK, a URL and an MCP argument, and one of
#: the display names carries a slash.
BUCKETS = (
    "broad",
    "blue_chip",
    "thematic",
    "speculative",
    "locked",
    "china",
    "leveraged",
)


def set_ticker_bucket(session: Session, *, ticker: str, bucket: str) -> TickerBucket:
    """Assign or reassign one ticker's bucket.

    Normalises the ticker here rather than at every read: the primary key
    only means "one bucket per security" if every writer agrees on the
    spelling.
    """
    # Checked here rather than by the type system. An enum on the request
    # model would have Pydantic reject a bad value BEFORE the handler runs,
    # returning 422 -- and this capability promises 400. Letting it through
    # to the database is worse still: the CHECK raises IntegrityError, which
    # surfaces as a 500.
    if bucket not in BUCKETS:
        raise ValueError(
            f"{bucket!r} is not one of the seven buckets: "
            f"{', '.join(BUCKETS)}"
        )

    key = ticker.strip().upper()
    row = session.get(TickerBucket, key)
    if row is None:
        row = TickerBucket(ticker=key, bucket=bucket)
        session.add(row)
    else:
        row.bucket = bucket
    session.commit()
    session.refresh(row)
    return row


def get_buckets(session: Session, tickers) -> dict[str, str]:
    """`{ticker: bucket}` for the tickers asked about, in ONE statement.

    Batched for the reason the price lookup beside it is batched: a
    per-position query costs nothing measurable on sqlite or on localhost,
    so the cost only appears once the database is hosted -- as "the console
    got slow", with nothing pointing at the cause.

    Tickers with no row are simply absent; the caller reports None for
    them rather than inventing a bucket.
    """
    wanted = {t.upper() for t in tickers}
    if not wanted:
        return {}
    rows = session.exec(
        select(TickerBucket).where(TickerBucket.ticker.in_(wanted))
    ).all()
    return {row.ticker: row.bucket for row in rows}

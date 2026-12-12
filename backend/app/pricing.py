from typing import Optional

from sqlmodel import Session

from app.models import Price
from app.services.prices import get_latest_price


def get_price(session: Session, ticker: str) -> Optional[Price]:
    """The stored quote for `ticker`, or None if there is no row at all.

    Reads the prices table; it does not fetch. Prices are written by the
    scheduled refresh path (see app/market_data.py), which is deliberately
    not importable from here: yfinance offers no per-call timeout on
    fast_info and can block for ~30s, and this function is called once per
    lot on every positions request. Keeping the fetch out of the read path
    is the whole point of the prices table.

    Returns the whole row rather than a bare float because callers need
    as_of_date to report staleness. None means no quote at all -- it never
    means zero, and it never triggers a live lookup.

    However old the returned row is, it is still returned: no server-side
    freshness threshold. A day-count threshold would misfire every weekend
    (Monday's newest price is Friday's) and every long holiday, so the age
    goes to the caller instead of being judged here.
    """
    return get_latest_price(session, ticker)

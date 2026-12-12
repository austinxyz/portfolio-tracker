"""Fetching prices from the outside world.

Deliberately isolated from the read path: app/pricing.py must not import
this module, and a test asserts that. Everything slow, flaky, or network-
bound lives here, behind the prices table.
"""

import logging
import math
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout, as_completed
from dataclasses import dataclass, field

import yfinance as yf

logger = logging.getLogger(__name__)

# Whole-batch wall clock, not per ticker. Comfortably under yfinance's own
# ~30s internal timeout so we give up before it does.
DEFAULT_DEADLINE_SECONDS = 20.0

MAX_WORKERS = 8


@dataclass
class FetchResult:
    prices: dict[str, float] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)


def _fetch_one(ticker: str) -> float:
    """One ticker's last price. Raises on anything unexpected."""
    return float(yf.Ticker(ticker).fast_info["lastPrice"])


def fetch_prices(
    tickers: list[str], deadline_seconds: float = DEFAULT_DEADLINE_SECONDS
) -> FetchResult:
    """Fetch every ticker, giving up on the batch after `deadline_seconds`.

    The deadline is enforced here rather than passed to yfinance, which
    offers no per-call timeout on fast_info and whose curl_cffi backend
    ignores the usual injected-session workaround. Whatever the library
    does internally, this function returns on time.

    Anything not finished by the deadline is reported as failed. Threads
    still in flight are abandoned, not joined -- they will unwind on
    yfinance's own timeout. That leaks at most one thread per ticker for a
    short while, which is an acceptable price on a write path a scheduled
    job hits a few times a day.
    """
    result = FetchResult()
    if not tickers:
        return result

    # NOT a `with` block: ThreadPoolExecutor.__exit__ calls shutdown(wait=True),
    # which joins every worker and would silently undo the deadline -- the
    # function would return only once the hung fetch finished anyway.
    executor = ThreadPoolExecutor(max_workers=min(len(tickers), MAX_WORKERS))
    try:
        futures = {executor.submit(_fetch_one, ticker): ticker for ticker in tickers}
        try:
            # timeout here bounds the whole iteration. Calling
            # future.result(timeout=...) per future instead would let total
            # time grow with the number of tickers.
            for future in as_completed(futures, timeout=deadline_seconds):
                ticker = futures[future]
                try:
                    result.prices[ticker] = future.result()
                except Exception:
                    # One bad ticker must not sink the batch: a delisted
                    # symbol or a fund with no lastPrice would otherwise cost
                    # us every other price in the same run. Detail goes to
                    # the log; the caller gets the symbol, not a traceback.
                    logger.warning(
                        "price fetch failed for ticker=%s", ticker, exc_info=True
                    )
                    result.failed.append(ticker)
        except FuturesTimeout:
            logger.warning(
                "price fetch hit the %.1fs deadline with %d/%d tickers done",
                deadline_seconds,
                len(result.prices) + len(result.failed),
                len(tickers),
            )

        # Whatever neither succeeded nor already failed ran out of time.
        # Checked before shutdown so cancellation state cannot confuse it.
        for ticker in tickers:
            if ticker not in result.prices and ticker not in result.failed:
                result.failed.append(ticker)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    return result


def fetch_closes(
    tickers: list[str],
    start: "date",
    end: "date",
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
) -> list[tuple[str, "date", float]]:
    """Every daily close in `[start, end]`, one row per (ticker, trading day).

    THE DATE COMES FROM THE BAR, not from the clock. That is the whole point:
    the old point fetch filed whatever it got under the run date, which is
    how the table ended up holding three dates three days apart with no way
    to tell a close from a mid-session quote.

    It also means weekends and holidays need no handling at all -- there is
    no bar for them, so there is no row. This module does not know what a
    trading day is and must not learn.

    `auto_adjust=False`: dividend-adjusted prices rewrite history
    retroactively when a dividend lands, and they rewrite it silently.

    It does NOT cover splits, and this comment used to say it did. The
    Close column is split-adjusted whatever the flag says. On 2026-10-18 a
    year-start mark for IPST came back as 31.20 when the real figure was
    1.56 -- the ticker reverse-split 1-for-20 on 2026-04-23, nine days
    AFTER the shares being priced had been sold, so the feed was quoting a
    share this account never held. The caller is what has to notice: a
    price for a date before a corporate action has to be crossed against a
    document from that date (a statement, a dividend row) before it is
    used as a basis. `yf.Ticker(t).splits` is the cheap way to ask.
    """
    import pandas as pd  # noqa: F401  (yfinance needs it; import surfaced early)

    if not tickers:
        return []

    uniq = sorted(set(tickers))

    def _download():
        return yf.download(
            uniq,
            start=start.isoformat(),
            end=(end + timedelta(days=1)).isoformat(),  # yfinance's end is exclusive
            progress=False,
            auto_adjust=False,
        )

    # One call now instead of one per ticker, so a hang costs the WHOLE
    # window rather than a single symbol -- the deadline matters more here,
    # not less.
    #
    # NOT a `with` block: ThreadPoolExecutor.__exit__ calls shutdown(wait=True),
    # which joins the hung worker and silently undoes the deadline. This
    # repository has measured that failure -- the symptom is the suite
    # hanging until the runner kills it, not a red test.
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(_download)
        try:
            frame = future.result(timeout=deadline_seconds)
        except FuturesTimeout:
            logger.warning(
                "close fetch hit the %.1fs deadline for %d tickers %s..%s",
                deadline_seconds, len(uniq), start, end,
            )
            return []
        except Exception:
            logger.warning("close fetch failed for %s..%s", start, end, exc_info=True)
            return []
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    if frame is None or frame.empty:
        return []

    closes = frame["Close"]
    rows: list[tuple[str, date, float]] = []
    # One column per ticker when several were asked for, a bare series when
    # exactly one was -- yfinance changes shape on you. fetch_closes_on
    # below carries the same branch.
    #
    # Getting this wrong is not a missing-rows bug: on the single-ticker
    # frame `closes.columns` yields the OHLCV field names, so the loop would
    # emit rows keyed by 'Close' and 'Open' as though those were tickers.
    def _keep(ticker: str, stamp, value) -> None:
        # isfinite FIRST, and it is not decoration: `float("nan") > 0` is
        # False so a naive check appears to stop NaN, but `inf > 0` is True
        # and would land an infinity in a numeric column. This repository
        # was already BLOCKED once for exactly this ordering.
        number = float(value)
        if math.isfinite(number) and number > 0:
            rows.append((ticker, stamp.date(), number))

    if hasattr(closes, "columns"):
        for ticker in closes.columns:
            for stamp, value in closes[ticker].items():
                _keep(str(ticker), stamp, value)
    else:
        for stamp, value in closes.items():
            _keep(uniq[0], stamp, value)
    return rows


def fetch_closes_on(tickers: list[str], on: "date") -> dict[str, float]:
    """Closing price for each ticker on the last session at or before `on`.

    Used to supply a year-start mark for lots nobody recorded one for. The
    window reaches back a week because the first of January is never a
    trading day and the days around it may not be either.

    "At or before" is the point, and it is a decision rather than an
    implementation detail. The baseline for a year's return is the LAST
    close of the prior year: measure from the first session of the new year
    instead and that session's move drops out of the year entirely.

    The statement figures already in the database are not all on one date --
    EBAY's matches 2025-12-30/31 to the cent and PLTR's matches 2026-01-02
    to the cent, 5.56% apart, because accounts reconcile on different days.
    Those are left as they are; anything fetched here uses the convention
    above. See the requirements doc, Q5.

    Returns only what it found. A ticker missing from the result is not
    zero and must not be treated as such -- the caller refuses that lot by
    name. Delisted symbols and typos both land here.
    """
    import pandas as pd  # noqa: F401  (yfinance needs it; import surfaced early)

    if not tickers:
        return {}

    frame = yf.download(
        sorted(set(tickers)),
        start=(on - timedelta(days=8)).isoformat(),
        end=(on + timedelta(days=1)).isoformat(),
        progress=False,
        auto_adjust=False,
    )
    if frame is None or frame.empty:
        return {}

    closes = frame["Close"]
    out: dict[str, float] = {}
    # One column per ticker when several were asked for, a bare series when
    # exactly one was -- yfinance changes shape on you.
    if hasattr(closes, "columns"):
        for t in closes.columns:
            series = closes[t].dropna()
            if not series.empty:
                out[str(t)] = float(series.iloc[-1])
    else:
        series = closes.dropna()
        if not series.empty:
            out[sorted(set(tickers))[0]] = float(series.iloc[-1])
    return out

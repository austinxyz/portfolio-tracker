"""Batch fetching: wall-clock bounded, partial failure tolerated.

yfinance 1.5.2 gives us no lever for a per-call timeout -- fast_info is a
parameterless property, and the curl_cffi backend defeats the usual trick of
injecting a requests.Session that clamps timeout=. Its internal default is
30s, so a single unlucky ticker can hang far longer than a request should.
The deadline therefore has to be enforced from outside, by us.

Every test here mocks the fetch. Nothing in this file may touch the network.
"""

import threading
import time
from unittest.mock import patch

from app.market_data import fetch_prices


def _fixed(prices: dict[str, float]):
    """Fetch stub: returns a price per ticker, raises for unknown ones."""

    def _fetch(ticker: str) -> float:
        return prices[ticker]

    return _fetch


def test_fetch_prices_returns_a_price_per_ticker():
    with patch("app.market_data._fetch_one", side_effect=_fixed({"NVDA": 150.0, "AVGO": 420.0})):
        result = fetch_prices(["NVDA", "AVGO"])

    assert result.prices == {"NVDA": 150.0, "AVGO": 420.0}
    assert result.failed == []


def test_fetch_prices_on_empty_ticker_list():
    """A brand-new database has no active lots; that is not an error."""
    with patch("app.market_data._fetch_one", side_effect=AssertionError("must not fetch")):
        result = fetch_prices([])

    assert result.prices == {}
    assert result.failed == []


def test_one_failing_ticker_does_not_sink_the_batch():
    def _fetch(ticker: str) -> float:
        if ticker == "BROKEN":
            raise ConnectionError("upstream said no")
        return 100.0

    with patch("app.market_data._fetch_one", side_effect=_fetch):
        result = fetch_prices(["NVDA", "BROKEN", "AVGO"])

    assert result.prices == {"NVDA": 100.0, "AVGO": 100.0}
    assert result.failed == ["BROKEN"]


def test_failure_list_carries_no_library_internals():
    """The caller gets ticker symbols, not stack traces.

    Failures surface through an MCP tool result, so leaking a traceback or
    an upstream error string there is noise at best and confusing at worst.
    """

    def _fetch(ticker: str) -> float:
        raise ConnectionError("HTTPSConnectionPool(host='query1.finance.yahoo.com')")

    with patch("app.market_data._fetch_one", side_effect=_fetch):
        result = fetch_prices(["NVDA"])

    assert result.failed == ["NVDA"]
    assert "HTTPSConnectionPool" not in repr(result)
    assert "Traceback" not in repr(result)


def test_unparseable_payload_counts_as_failure_not_a_price():
    """Some illiquid tickers and mutual funds come back without lastPrice.

    That must land in `failed`, never as a price of 0 -- a zero would flow
    into market value as if the position were worthless.
    """

    def _fetch(ticker: str) -> float:
        if ticker == "SOMEFUND":
            raise KeyError("lastPrice")
        return 100.0

    with patch("app.market_data._fetch_one", side_effect=_fetch):
        result = fetch_prices(["NVDA", "SOMEFUND"])

    assert result.prices == {"NVDA": 100.0}
    assert result.failed == ["SOMEFUND"]
    assert "SOMEFUND" not in result.prices


# --- wall-clock deadline -------------------------------------------------

DEADLINE = 0.5  # seconds; short enough that a real hang is unmistakable


def _blocking_fetch(blocked: set[str], forever: threading.Event):
    def _fetch(ticker: str) -> float:
        if ticker in blocked:
            forever.wait()  # never set during the test
            raise AssertionError("unreachable")
        return 100.0

    return _fetch


def test_one_hung_ticker_does_not_hold_up_the_others():
    """The deadline is ours, not yfinance's.

    The elapsed-time assertion is the point of this test. Without it, an
    implementation that simply waited for every thread would still pass --
    the mock happens to be fast for two of the three tickers, so only the
    clock reveals whether the hung one was actually abandoned.
    """
    forever = threading.Event()
    try:
        with patch("app.market_data._fetch_one", side_effect=_blocking_fetch({"HUNG"}, forever)):
            started = time.monotonic()
            result = fetch_prices(["NVDA", "HUNG", "AVGO"], deadline_seconds=DEADLINE)
            elapsed = time.monotonic() - started

        assert elapsed < DEADLINE * 4, f"took {elapsed:.2f}s -- the deadline did not hold"
        assert result.prices == {"NVDA": 100.0, "AVGO": 100.0}
        assert result.failed == ["HUNG"]
    finally:
        forever.set()  # let the abandoned thread die with the test


def test_every_ticker_hung_still_returns_within_the_deadline():
    forever = threading.Event()
    try:
        with patch(
            "app.market_data._fetch_one",
            side_effect=_blocking_fetch({"NVDA", "AVGO"}, forever),
        ):
            started = time.monotonic()
            result = fetch_prices(["NVDA", "AVGO"], deadline_seconds=DEADLINE)
            elapsed = time.monotonic() - started

        assert elapsed < DEADLINE * 4, f"took {elapsed:.2f}s -- the deadline did not hold"
        assert result.prices == {}
        assert sorted(result.failed) == ["AVGO", "NVDA"]
    finally:
        forever.set()


def test_deadline_is_for_the_whole_batch_not_per_ticker():
    """A per-future timeout would make total time scale with ticker count.

    Six hung tickers against a per-ticker deadline would take 6 x DEADLINE;
    against a batch deadline it stays at roughly one.
    """
    forever = threading.Event()
    hung = {f"HUNG{i}" for i in range(6)}
    try:
        with patch("app.market_data._fetch_one", side_effect=_blocking_fetch(hung, forever)):
            started = time.monotonic()
            fetch_prices(sorted(hung), deadline_seconds=DEADLINE)
            elapsed = time.monotonic() - started

        assert elapsed < DEADLINE * 4, (
            f"took {elapsed:.2f}s for 6 tickers -- looks like a per-ticker timeout"
        )
    finally:
        forever.set()


def test_no_test_in_this_file_reaches_the_network():
    """_fetch_one is the only door to yfinance, and every test stubs it.

    Guards against a future test that forgets the patch: with yf.Ticker
    itself rigged to blow up, an unmocked call fails loudly instead of
    quietly making a real request from CI.
    """

    def _explode(*args, **kwargs):
        raise AssertionError("tests must not hit yfinance")

    with patch("app.market_data.yf.Ticker", side_effect=_explode):
        result = fetch_prices(["NVDA"], deadline_seconds=DEADLINE)

    # The real _fetch_one ran, hit the rigged yf.Ticker, and was recorded as
    # a failure rather than escaping as an exception.
    assert result.prices == {}
    assert result.failed == ["NVDA"]


# --- range fetch: the date comes from the data ---------------------------
#
# fetch_closes returns one row per (ticker, trading day) with the day taken
# from the bar itself. The old point fetch filed everything under the run
# date, which is how the table ended up with three dates three days apart
# and no way to tell a close from a mid-session quote.
#
# Every test below builds a real pandas frame shaped the way yfinance shapes
# one, and patches yf.download. Nothing here touches the network.

from datetime import date as _date

import pandas as pd
import pytest

from app.market_data import fetch_closes


def _frame(closes_by_ticker: dict[str, dict[str, float]]) -> pd.DataFrame:
    """A multi-ticker download frame: columns are ('Close', <ticker>)."""
    days = sorted({d for per in closes_by_ticker.values() for d in per})
    index = pd.DatetimeIndex([pd.Timestamp(d) for d in days])
    data = {
        ("Close", t): [closes_by_ticker[t].get(d) for d in days]
        for t in closes_by_ticker
    }
    return pd.DataFrame(data, index=index)


def test_fetch_closes_dates_come_from_the_bars_not_the_run_date():
    frame = _frame({"NVDA": {
        "2026-08-11": 100.0, "2026-08-12": 101.0,
        "2026-08-13": 102.0, "2026-08-14": 103.0,
    }})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 11), _date(2026, 8, 14))

    got = sorted(d for _, d, _ in rows)
    assert got == [
        _date(2026, 8, 11), _date(2026, 8, 12),
        _date(2026, 8, 13), _date(2026, 8, 14),
    ], f"expected the four bar dates, got {got}"


def test_fetch_closes_produces_no_rows_for_a_weekend():
    # 8/7 is a Friday and 8/10 the following Monday. The market is shut in
    # between, so yfinance returns no bars for 8/8 and 8/9 -- and that is
    # the entire mechanism by which this system avoids needing a calendar.
    frame = _frame({"NVDA": {"2026-08-07": 100.0, "2026-08-10": 104.0}})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 7), _date(2026, 8, 10))

    got = sorted(d for _, d, _ in rows)
    assert got == [_date(2026, 8, 7), _date(2026, 8, 10)], got
    assert _date(2026, 8, 8) not in got and _date(2026, 8, 9) not in got


def test_fetch_closes_asks_for_unadjusted_prices():
    # A constraint, not an implementation detail: auto_adjust=True rewrites
    # dividends and splits back through the whole series, silently.
    frame = _frame({"NVDA": {"2026-08-11": 100.0}})
    with patch("yfinance.download", return_value=frame) as download:
        fetch_closes(["NVDA"], _date(2026, 8, 11), _date(2026, 8, 11))

    assert download.call_args.kwargs["auto_adjust"] is False


def test_fetch_closes_dates_do_not_track_the_requested_start():
    # The four-bar case above cannot tell "date from the bar" apart from
    # "date counted from start", because there the two coincide. Here the
    # window opens on a Saturday and the first bar is the following Monday,
    # so counting from start would file Monday's close under 8/8.
    frame = _frame({"NVDA": {"2026-08-10": 104.0, "2026-08-11": 105.0}})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 8), _date(2026, 8, 11))

    got = sorted(d for _, d, _ in rows)
    assert got == [_date(2026, 8, 10), _date(2026, 8, 11)], got


def _single_ticker_frame(closes: dict[str, float]) -> pd.DataFrame:
    """The FLATTENED shape: 'Close' is a bare column with no ticker level.

    yfinance 1.5.2 defaults multi_level_index=True, so a one-ticker download
    still comes back with a ticker level -- the case covered by
    test_fetch_closes_handles_the_default_single_ticker_shape below. This
    flattened frame is what multi_level_index=False (and older versions)
    produce, and the branch guarding it is defence rather than the everyday
    path.

    It is worth keeping because the failure is not "rows go missing":
    `closes.columns` on this frame yields the OHLCV field names, so the loop
    would emit rows keyed by 'Close' and 'Open' as though those were tickers.
    """
    days = sorted(closes)
    index = pd.DatetimeIndex([pd.Timestamp(d) for d in days])
    return pd.DataFrame({"Close": [closes[d] for d in days]}, index=index)


def test_fetch_closes_parses_several_tickers_independently():
    # The multi-column branch, exercised with genuinely more than one ticker.
    # Every other case here passes a single key, which cannot catch a loop
    # that pairs the wrong series with the wrong symbol.
    frame = _frame({
        "NVDA": {"2026-08-11": 100.0, "2026-08-12": 101.0},
        "AVGO": {"2026-08-11": 400.0, "2026-08-12": 402.0},
    })
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA", "AVGO"], _date(2026, 8, 11), _date(2026, 8, 12))

    assert sorted(rows) == [
        ("AVGO", _date(2026, 8, 11), 400.0),
        ("AVGO", _date(2026, 8, 12), 402.0),
        ("NVDA", _date(2026, 8, 11), 100.0),
        ("NVDA", _date(2026, 8, 12), 101.0),
    ], rows


def test_fetch_closes_handles_the_default_single_ticker_shape():
    # yfinance 1.5.2 has multi_level_index=True by default, so asking for one
    # ticker still returns a ticker level. This -- not the flattened frame --
    # is the shape production actually meets.
    frame = _frame({"NVDA": {"2026-08-11": 100.0, "2026-08-12": 101.0}})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 11), _date(2026, 8, 12))

    assert sorted(rows) == [
        ("NVDA", _date(2026, 8, 11), 100.0),
        ("NVDA", _date(2026, 8, 12), 101.0),
    ], rows


def test_fetch_closes_handles_the_flattened_single_ticker_shape():
    frame = _single_ticker_frame({"2026-08-11": 100.0, "2026-08-12": 101.0})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 11), _date(2026, 8, 12))

    assert sorted(rows) == [
        ("NVDA", _date(2026, 8, 11), 100.0),
        ("NVDA", _date(2026, 8, 12), 101.0),
    ], rows


@pytest.mark.parametrize(
    "bad, why",
    [
        (float("nan"), "halted or delisted tickers come back as NaN"),
        (0.0, "prices.price has a > 0 constraint; 0 would be rejected at insert"),
        (-1.0, "a negative close is not a price"),
        (float("inf"), "isfinite must come FIRST: inf sails through `> 0`"),
    ],
)
def test_fetch_closes_drops_unusable_values(bad, why):
    # Filtered here rather than left to the database: letting the insert
    # raise would sink every other row in the same batch.
    frame = _frame({"NVDA": {"2026-08-11": bad, "2026-08-12": 101.0}})
    with patch("yfinance.download", return_value=frame):
        rows = fetch_closes(["NVDA"], _date(2026, 8, 11), _date(2026, 8, 12))

    assert [(t, d, v) for t, d, v in rows] == [
        ("NVDA", _date(2026, 8, 12), 101.0)
    ], why


def test_fetch_closes_returns_within_the_deadline_when_the_download_hangs():
    # The range fetch collapses N calls into ONE, which makes the deadline
    # MORE load-bearing, not less: previously a hang cost one ticker, now it
    # costs every row in the window. yfinance still offers no timeout we can
    # pass in, so the bound has to be imposed from outside.
    release = threading.Event()

    def _hang(*args, **kwargs):
        release.wait(30)
        raise AssertionError("should have been abandoned")

    started = time.monotonic()
    try:
        with patch("yfinance.download", side_effect=_hang):
            rows = fetch_closes(
                ["NVDA", "AVGO"], _date(2026, 8, 11), _date(2026, 8, 14),
                deadline_seconds=0.5,
            )
    finally:
        release.set()
    elapsed = time.monotonic() - started

    assert rows == []
    assert elapsed < 10, f"took {elapsed:.1f}s; the deadline did not hold"

"""The single definition of "today" for this project.

Every business date here belongs to a US market trading day, but the backend
runs on Render in UTC. Friday 20:00 ET is already Saturday in UTC, so a
server-local date would file Friday's closing price under a day the market
never opened -- after which "does this ticker have a price for today?" is
permanently wrong, and wrong quietly.
"""

from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.market_calendar import market_today


def test_market_today_uses_eastern_not_server_timezone():
    """Friday 20:00 ET is Saturday 00:00 UTC -- it must still be Friday."""
    friday_evening_et = datetime(2026, 8, 7, 20, 0, tzinfo=ZoneInfo("America/New_York"))
    assert friday_evening_et.astimezone(ZoneInfo("UTC")).date() == date(2026, 8, 8)  # Saturday

    with patch("app.market_calendar.datetime") as mock_datetime:
        mock_datetime.now.return_value = friday_evening_et
        assert market_today() == date(2026, 8, 7)  # Friday

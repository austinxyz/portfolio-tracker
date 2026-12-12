"""The project's single source of "today".

Prices are US market closing prices, so every business date here belongs to a
trading day in `America/New_York`. The backend runs on Render in UTC, where
Friday 20:00 ET is already Saturday -- using a server-local date would file
Friday's close under a day the market never opened.

Three places need "today" (the default `as_of_date` when fetching, the basis
for `price_age_days`, and the daily-snapshot same-day check) and they must
never disagree with each other, so they all call this one function rather than
each spelling out the conversion. Do not use `date.today()` anywhere in
business logic.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

MARKET_TZ = ZoneInfo("America/New_York")


def market_today() -> date:
    return datetime.now(MARKET_TZ).date()

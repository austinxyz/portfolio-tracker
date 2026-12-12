"""Rebuild a Robinhood lot's trade history from the broker's own CSV.

Named for the account, not for the weekly DCA it was written for: it now
rebuilds any ticker named with --ticker, creates the lot when the ledger
has never had one, and closes it when the year's trades end at zero.

WRITES TO THE DATABASE, and only with --write. Dry run by default, and the
dry run walks the whole write path before rolling back rather than returning
early -- a dry run that adds nothing satisfies "the tables did not change"
while hiding every uniqueness or CHECK conflict that only surfaces on a real
run.

WHY THIS EXISTS. The RH QQQ and VOO rows were reconstructed by OCR from
monthly PDFs. Prices came through to the cent and share counts to four
decimal places, but the DATES did not: five trades sit a week away from when
they happened, one QQQ buy is filed under VOO, and four "month-statement gap"
plug rows stand in for real trades -- one of them doubling a week's size and
inventing its price. None of this is visible in any aggregate, because the
plugs were sized to make the monthly totals come out right.

The CSV is the same activity, machine-readable, to six decimal places. So
this replaces the window it covers rather than patching twenty-odd rows --
every patch would need its overwritten value re-derived, and those are gone.

WHAT IT DOES NOT TOUCH. Trades after the CSV's last day: those came from the
July/August/September PDFs and were reconciled per-trade against them. Other
tickers in the same account (OKLO, POET, VT, VTI, ...) also appear in the
CSV, and their lots hold no trade history at all -- that is a separate job
with a separate decision behind it, not a side effect of this one.

THE OPENING BALANCE. It was wrong too, and by far more than any trade.
`lots.opening_shares` and `annual_baselines.shares` both said VOO held
21.9163 shares on Jan 1; the January statement says 23.099302 at month end,
and that month's five buys total 1.971261, so Jan 1 was 21.128041. QQQ's
22.0052 is the same figure rounded to four places -- same statement, same
procedure, one number right and one 0.788259 off, which is what a
transcription slip looks like rather than a bad method.

The two columns are two recordings of that one fact, and this script moves
them together. Leaving one behind is the worse failure: two answers to "what
did I hold on Jan 1", both with tests, disagreeing -- and the annual cards
read the baseline while the positions page reads the lot.

THREE DOCUMENTS, AND WHY IT IS NOT TWO. January fixes the start, the CSV
fixes the middle, September fixes the end, and the run is refused unless all
three meet. Robinhood also states a holding twice a quarter without being
asked -- each dividend row carries the share count that earned it, as of the
RECORD date, `R/D 2026-06-26 P/D 2026-06-30 - 31.223884 shares` -- and those
are checked too, which pins the middle at two interior points rather than
only at its ends.

The first version of this script solved the opening balance from the
September figure instead of reading it from January. Every check then became
incapable of failing: a wrong --expected-shares, or a CSV missing thirty
trades, was absorbed into the opening balance, and the run still reported
every anchor at +0.000000. Two probes passed that should have failed. An
assertion fed a number the script derived cannot refuse anything.

INVOCATION:

    cd backend && uv run python ../scripts/rebuild_rh_from_csv.py \\
        --user-id <sub> --csv ../statement/a.csv --csv ../statement/b.csv \\
        --opening QQQ=22.005151,VOO=21.128041 \\
        --expected-shares QQQ=36.680204,VOO=35.883728 [--write]

Both figures come from statements, neither from the ledger: --opening from
JANUARY, --expected-shares from SEPTEMBER. Reading either out of
lots.opening_shares or annual_baselines would be feeding the script the
values it exists to doubt -- and the current ledger values are refused, as
they should be.

RE-RUNNING AFTER A REAL WRITE. The expected values do NOT flip. They name an
end state, not a delta, so the same command is the verification -- but read
the right line. The window is deleted and reinserted unconditionally, so the
steady state is "removing 64, inserting 64", NOT zero: equal counts say
nothing by themselves, because the first run reports them too once it has
replaced 59 rows with 64. The line that distinguishes them is `of which N
differ`, which must be 0, together with `opening balance: unchanged`.
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import os
import re
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

try:
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session, create_engine, select

    from app.models import (
        Account, AnnualBaseline, Lot, LotStatus, Trade, TradeAction,
    )
except ImportError as exc:  # pragma: no cover - mirrors apply_broker_costs
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/rebuild_rh_from_csv.py --help\n"
    ) from exc


ACCOUNT = "RH"
NOTE = "券商 CSV 重建（全精度）"

# Shares agreeing to five decimal places is the same trade: the ledger's old
# rows were truncated to four, and the CSV carries six.
SHARE_EPS = 5e-5
PRICE_EPS = 5e-3
# Float noise only. NOT the share tolerance above: that one exists because
# the old rows were truncated to four places, and the opening balance is
# the one figure that must not inherit that truncation. Solving it from the
# broker's six-place counts makes `opening + trades == current_shares` hold
# exactly, and a 5e-5 threshold here would leave QQQ's 0.000049 in place --
# small, but it is the whole of the difference between an identity that
# holds and one that nearly holds.
OPENING_EPS = 1e-9
# Half a cent. A sheet-sourced basis is stored to the cent, so anything
# inside this is that rounding and anything outside is two documents
# disagreeing about what the shares cost.
COST_EPS = Decimal("0.005")


def _row(ticker: str, when, shares, price) -> tuple:
    """One trade, in a form the two sides can actually be compared in.

    SQLModel hands back floats and the CSV parses to Decimal, and
    `Decimal("0.398495") == 0.398495` is False -- so comparing them raw
    reports every row as changed even when the database already holds
    exactly what is about to be written. Quantizing both to the precision
    the broker publishes is what makes "of which N differ" mean anything.
    """
    return (
        ticker,
        when,
        Decimal(str(shares)).quantize(Decimal("0.000001")),
        Decimal(str(price)).quantize(Decimal("0.00001")),
    )


class RebuildRejected(Exception):
    """The run was refused, and nothing was written."""


class CsvUnusable(Exception):
    """The CSV could not be read, and the database was never opened."""


@dataclass(frozen=True)
class CsvTrade:
    ticker: str
    trade_date: date
    action: str
    shares: Decimal
    price: Decimal


@dataclass(frozen=True)
class Anchor:
    """A share count the broker states, keyed to the date it describes."""

    ticker: str
    record_date: date
    shares: Decimal


@dataclass
class Plan:
    window_start: date
    window_end: date
    removing: list = field(default_factory=list)
    inserting: list = field(default_factory=list)
    opening_moves: list = field(default_factory=list)
    anchors: list = field(default_factory=list)
    created: list = field(default_factory=list)
    ending: dict = field(default_factory=dict)


def _money(raw: str) -> Decimal:
    """A dollar cell. Parentheses mean negative, which is how the Amount
    column writes every debit -- `($250.00)` for a purchase."""
    text = raw.replace("$", "").replace(",", "").strip()
    if text.startswith("(") and text.endswith(")"):
        return -Decimal(text[1:-1])
    return Decimal(text)


def _iso(raw: str) -> date:
    month, day, year = raw.strip().split("/")
    return date(int(year), int(month), int(day))


def read_csv_activity(paths, tickers) -> tuple[list, list]:
    """Pull the buys/sells and the dividend share counts out of the exports.

    Several exports overlap -- a one-month file inside a year-to-date one --
    so rows are keyed rather than appended. Two exports that disagree about
    the same trade are a refusal, not a last-writer-wins merge: picking one
    silently is how a wrong figure gets laundered into "the broker said so".
    """
    # Keyed (ticker, date, action) -> the fills of that day, IN ORDER. Not
    # one trade per key: VTI bought 0.305325 and 70 shares on 2026-04-17 at
    # the same price, two fills of one order, and a key that cannot hold
    # both silently drops one. QQQ and VOO never do this, which is why the
    # first version got away with it.
    per_file: list = []
    anchors: dict = {}
    for path in paths:
        day: dict = {}
        resolved = Path(path).expanduser()
        if not resolved.exists():
            raise CsvUnusable(
                f"activity export not found at {resolved}\n\n"
                "PowerShell does not expand ~ for a native program, and it "
                "passes the tilde through literally. Give a real path, or "
                "quote one your shell has already expanded."
            )
        with io.open(resolved, encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not (row.get("Activity Date") or "").strip():
                    continue
                code = (row.get("Trans Code") or "").strip()
                ticker = (row.get("Instrument") or "").strip().upper()
                if ticker not in tickers:
                    continue
                when = _iso(row["Activity Date"])
                if code in ("Buy", "Sell"):
                    # Amount over Quantity, NOT the Price column. Price is a
                    # rounded average of the order's fills, and the error
                    # runs both ways: MAGC 100 shares priced 21.16 settled
                    # for 2116.30 (0.30 more than the column implies), AREC
                    # 200 at 2.24 for 446.96 (1.04 less). Amount is what
                    # actually moved, so shares * price lands on it exactly
                    # -- which is the figure a realised gain is made of.
                    #
                    # Whether Amount is gross or net of the regulatory fees
                    # is not settled by any statement on hand (none of the
                    # four PDFs covers a month with a sale). It does not
                    # change this: net or gross, Amount is the cash that
                    # moved, and fees of 0 against it double-counts nothing.
                    qty = Decimal(row["Quantity"].strip())
                    shown = _money(row["Price"])
                    effective = (_money(row["Amount"]).copy_abs() / qty).quantize(
                        Decimal("0.0000001")
                    )
                    if shown > 0 and abs(effective - shown) / shown > Decimal("0.01"):
                        raise CsvUnusable(
                            f"{ticker} {when} {code}: the Amount works out to "
                            f"{effective} per share but the Price column says "
                            f"{shown}. More than a rounded average of fills "
                            "can explain, so this export is not the shape "
                            "this script reads."
                        )
                    found = CsvTrade(
                        ticker=ticker,
                        trade_date=when,
                        action=code.lower(),
                        shares=qty,
                        price=effective,
                    )
                    day.setdefault((ticker, when, code.lower()), []).append(found)
                elif code == "CDIV":
                    # The payment date is in the Activity Date column; the
                    # count describes the RECORD date, which is only in the
                    # description. Using the payment date moves the cutoff
                    # across a weekly buy and makes a correct rebuild look
                    # off by one trade -- which it did, twice, before this
                    # read the R/D out.
                    text = row.get("Description") or ""
                    on = re.search(r"R/D (\d{4}-\d{2}-\d{2})", text)
                    count = re.search(r"- ([\d.]+) shares at", text)
                    if not (on and count):
                        continue
                    record = date.fromisoformat(on.group(1))
                    anchors[(ticker, record)] = Anchor(
                        ticker=ticker,
                        record_date=record,
                        shares=Decimal(count.group(1)),
                    )
        per_file.append(day)

    # Exports overlap -- a one-month file inside a year-to-date one. Two of
    # them covering the same day must list the same fills; picking one
    # silently is how a wrong figure gets laundered into "the broker said
    # so".
    trades: dict = {}
    for day in per_file:
        for key, fills in day.items():
            seen = trades.get(key)
            if seen is None:
                trades[key] = fills
                continue
            if sorted((f.shares, f.price) for f in seen) != sorted(
                (f.shares, f.price) for f in fills
            ):
                raise CsvUnusable(
                    f"two exports disagree about {key[0]} {key[1]} {key[2]}: "
                    + " / ".join(f"{f.shares}@{f.price}" for f in seen)
                    + "  vs  "
                    + " / ".join(f"{f.shares}@{f.price}" for f in fills)
                )
    flat = [t for fills in trades.values() for t in fills]
    missing = sorted(set(tickers) - {t.ticker for t in flat})
    if missing:
        raise CsvUnusable(
            "no buys or sells in any export given for "
            f"{', '.join(missing)} -- a ticker with nothing to rebuild is "
            "almost always the wrong export or a typo, not an empty year"
        )
    return (
        sorted(flat, key=lambda t: (t.trade_date, t.ticker, t.shares)),
        sorted(anchors.values(), key=lambda a: (a.ticker, a.record_date)),
    )


def parse_share_pairs(raw: str, flag: str, tickers) -> dict:
    """TICKER=number pairs, every rebuilt ticker required.

    Required rather than defaulted: a ticker left out would fall back to
    whatever the ledger already holds, which is the figure this script
    exists to doubt.
    """
    out: dict = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise CsvUnusable(f"{flag} wants TICKER=number pairs, got {part!r}")
        ticker, value = part.split("=", 1)
        out[ticker.strip().upper()] = Decimal(value.strip())
    missing = [t for t in tickers if t not in out]
    if missing:
        raise CsvUnusable(
            f"{flag} must name every ticker this rebuilds; "
            f"missing {', '.join(missing)}"
        )
    return out


def _find_or_create_lot(session, *, user_id, account, ticker, target, plan):
    """The lot, created if the account holds no record of this ticker.

    Creating one is how a position that opened AND closed inside the year
    gets into the ledger at all -- there is nothing for it to attach to
    otherwise, and on the first real run seven of them were simply absent:
    sales in a TAXABLE account that no realised figure had ever seen.
    """
    lot = session.exec(
        select(Lot).where(
            Lot.user_id == user_id,
            Lot.account_id == account.id,
            Lot.ticker == ticker,
        )
    ).first()
    if lot is not None:
        return lot
    lot = Lot(
        id=uuid.uuid4(),
        user_id=user_id,
        account_id=account.id,
        ticker=ticker,
        current_shares=0.0,
        status=LotStatus.closed if target <= 0 else LotStatus.active,
        # Matching the ten closed lots already in the table, which all
        # carry avg_cost 0 rather than NULL. Not a cost claim -- a lot
        # holding no shares has no cost per share -- but inventing a NULL
        # where the column has never been null anywhere would make this the
        # first, and `lots_avg_cost_and_source_together` would then want a
        # NULL source too. 'recorded' because the trades below are where
        # every figure on this lot comes from.
        avg_cost=0.0,
        avg_cost_source="recorded",
    )
    session.add(lot)
    session.flush()
    plan.created.append((ticker, "closed" if target <= 0 else "active"))
    return lot


def _replace_window(session, *, lot, ticker, start, end, mine, plan):
    """Swap the window's rows for the CSV's, and hand back what follows."""
    for row in session.exec(
        select(Trade).where(
            Trade.lot_id == lot.id,
            Trade.trade_date >= start,
            Trade.trade_date <= end,
        )
    ).all():
        # Refuse rather than discard. These rows are plain trades today,
        # but a cost-basis annotation or an RSU mark is a fact no CSV
        # carries, so deleting one would destroy the only copy.
        if (
            row.cost_basis_per_share is not None
            or row.cost_basis_source is not None
            or row.cost_basis_broker is not None
            or row.realized_short_term_broker is not None
            or row.realized_long_term_broker is not None
            or row.kind is not None
            or float(row.fees) != 0.0
        ):
            raise RebuildRejected(
                f"{ticker} {row.trade_date} carries data the CSV cannot "
                "replace (cost basis, realized figures, kind or fees). "
                "Nothing was written."
            )
        plan.removing.append(_row(ticker, row.trade_date, row.shares, row.price))
        session.delete(row)

    for found in mine:
        session.add(
            Trade(
                id=uuid.uuid4(),
                lot_id=lot.id,
                action=TradeAction(found.action),
                shares=float(found.shares),
                price=float(found.price),
                fees=0.0,
                trade_date=found.trade_date,
                note=NOTE,
            )
        )
        plan.inserting.append(
            _row(ticker, found.trade_date, found.shares, found.price)
        )

    return session.exec(
        select(Trade).where(Trade.lot_id == lot.id, Trade.trade_date > end)
    ).all()


def _settle_baseline(session, *, lot, ticker, opening, year, plan):
    """Make the year-start row say what January says, or remove it."""
    baseline = session.exec(
        select(AnnualBaseline).where(
            AnnualBaseline.lot_id == lot.id,
            AnnualBaseline.as_of_date == date(year, 1, 1),
        )
    ).first()
    if baseline is None:
        # Left to seed_annual_baselines.py, which fetches the year-start
        # close and marks it derived_close. Writing one here would need a
        # price this script has no source for, and guessing a price is how
        # the wrong baselines described below came to exist.
        return
    old = Decimal(str(baseline.shares))
    if opening <= 0:
        # A lot opened inside the year held nothing on January 1, and
        # `annual_baselines_shares_positive` forbids saying so with a zero
        # -- rightly, because a baseline IS the claim that shares were
        # carried in. The row has to go.
        #
        # Not cosmetic, and not rare. seed_annual_baselines derives the
        # count from `shares_held_at(as_of, current_shares, trades)`, which
        # with no trades recorded returns current_shares -- so every RH lot
        # was given a January 1 position equal to what it holds today.
        # Three lots bought in April and May each claimed a January 1
        # position that never existed, and a fourth claimed half the shares
        # it held. The seeder cannot tell "unchanged all year" from "no
        # trades recorded"; both produce exactly this row.
        plan.opening_moves.append(("annual_baselines", ticker, old, "deleted"))
        session.delete(baseline)
    elif abs(opening - old) > OPENING_EPS:
        plan.opening_moves.append(("annual_baselines", ticker, old, opening))
        baseline.shares = float(opening)
        session.add(baseline)


def _settle_basis(lot, *, ticker, shares, cost):
    """Decide what the lot's cost per share should say, and why."""
    if shares <= 0:
        # Closed. A cost per share over zero shares is not a number, and
        # the convention already in the table is 0.
        lot.avg_cost = 0.0
        lot.avg_cost_source = "recorded"
        return "closed, avg_cost 0"
    if lot.avg_cost_source in (None, "recorded"):
        lot.avg_cost = float(cost / shares)
        lot.avg_cost_source = "recorded"
        return "recorded"
    # 'broker_sheet' and 'computed_holdings' mean this figure was checked
    # against a broker document on avg_cost_as_of, and
    # `lots_avg_cost_as_of_only_when_checked` ties the two together:
    # re-sourcing to 'recorded' would force that date to NULL and throw the
    # check away. A basis derived here is not better evidence than one read
    # off the broker's own sheet, so the sheet keeps it -- but the two now
    # have to agree, and a disagreement is the finding, not something to
    # overwrite silently.
    stored = Decimal(str(lot.avg_cost))
    if cost is None:
        # No year-start mark, so there is nothing to compare against. Said
        # out loud rather than reported as agreement: a check that could
        # not run is not a check that passed.
        return f"{lot.avg_cost_source} kept ({stored}), NOT CHECKED"
    if abs(stored - cost / shares) > COST_EPS:
        raise RebuildRejected(
            f"{ticker} carries a {lot.avg_cost_source} basis of {stored} "
            f"checked on {lot.avg_cost_as_of}, but these trades work out to "
            f"{cost / shares}. One of them is wrong and this script cannot "
            "tell which. Nothing was written."
        )
    return f"{lot.avg_cost_source} kept ({stored}), trades agree"


def _check_anchors(*, ticker, opening, mine, anchors, plan):
    """Replay to each date the broker published a share count for.

    Evidence only because nothing above was derived from these numbers --
    the opening comes from January, the trades from the CSV.
    """
    for anchor in anchors:
        if anchor.ticker != ticker:
            continue
        held = opening + sum(
            (t.shares if t.action == "buy" else -t.shares)
            for t in mine
            if t.trade_date <= anchor.record_date
        )
        delta = held - anchor.shares
        plan.anchors.append(
            (ticker, anchor.record_date, anchor.shares, held, delta)
        )
        if abs(delta) > SHARE_EPS:
            raise RebuildRejected(
                f"{ticker} held {held} on {anchor.record_date} by this "
                f"rebuild, but the broker paid a dividend on {anchor.shares} "
                f"that day ({delta:+f}). Nothing was written."
            )


def _walk(opening, mark, mine, after):
    """Shares and running cost, in date order, over window then tail.

    `cost` stays None when no year-start mark is available: a position
    carried in from January has a cost this script cannot know, and
    carrying zero instead would report the whole of it as gain.
    """
    later = sorted(
        (
            CsvTrade(
                ticker="",
                trade_date=r.trade_date,
                action=r.action.value,
                shares=Decimal(str(r.shares)),
                price=Decimal(str(r.price)),
            )
            for r in after
        ),
        key=lambda t: t.trade_date,
    )
    shares = opening
    cost = None if mark is None else opening * mark
    for found in list(mine) + later:
        if found.action == "buy":
            shares += found.shares
            if cost is not None:
                cost += found.shares * found.price
        else:
            if cost is not None and shares > 0:
                cost -= (cost / shares) * found.shares
            shares -= found.shares
    return shares, cost


def rebuild(
    session,
    *,
    user_id: str,
    csv_trades: list,
    anchors: list,
    openings: dict,
    expected_shares: dict,
    tickers,
    write: bool,
) -> Plan:
    """Replace the covered window, move the opening balances, check anchors."""
    start = min(t.trade_date for t in csv_trades)
    end = max(t.trade_date for t in csv_trades)
    plan = Plan(window_start=start, window_end=end)

    account = session.exec(
        select(Account).where(Account.user_id == user_id, Account.name == ACCOUNT)
    ).first()
    if account is None:
        raise RebuildRejected(f"no account named {ACCOUNT!r} for this user")

    for ticker in tickers:
        target = expected_shares[ticker]
        # Read off the JANUARY statement, and deliberately not solved from
        # the September one. The first version did solve it -- and that made
        # every check below incapable of failing: a wrong --expected-shares,
        # or a CSV missing thirty trades, was absorbed into the opening
        # balance and the run still reported every anchor at +0.000000. Two
        # probes passed that should have failed. Three independent documents
        # have to agree instead: January fixes the start, the CSV fixes the
        # middle, September fixes the end.
        opening = openings[ticker]
        lot = _find_or_create_lot(
            session, user_id=user_id, account=account, ticker=ticker,
            target=target, plan=plan,
        )
        mine = [t for t in csv_trades if t.ticker == ticker]
        after = _replace_window(
            session, lot=lot, ticker=ticker, start=start, end=end,
            mine=mine, plan=plan,
        )

        net_after = sum(
            (Decimal(str(r.shares)) if r.action == TradeAction.buy
             else -Decimal(str(r.shares)))
            for r in after
        ) or Decimal(0)
        net_window = sum(
            (t.shares if t.action == "buy" else -t.shares) for t in mine
        )

        # opening_shares and opening_cost_per_share are a PAIR, written
        # together by migrate_from_markdown from the rows noted
        # `Jan1开盘余额`. Half of it is worse than none: seed_annual_baselines
        # branches on `opening_shares > 0` and then demands the price,
        # raising BaselineUnusable and refusing the WHOLE run -- so filling
        # in a share count for a lot that has no year-start price would
        # block the very step that supplies the baseline. For those lots
        # the year-start fact belongs in annual_baselines, which is what
        # that table says it is for.
        old_opening = Decimal(str(lot.opening_shares or 0))
        if (
            abs(opening - old_opening) > OPENING_EPS
            and lot.opening_cost_per_share is not None
        ):
            plan.opening_moves.append(("lots", ticker, old_opening, opening))
            lot.opening_shares = float(opening)
        _settle_baseline(
            session, lot=lot, ticker=ticker, opening=opening,
            year=start.year, plan=plan,
        )

        # Cost carried in on the year-start MARK, which is the basis the
        # annual cards already use. Not an acquisition cost: nobody has one
        # for the shares held on January 1, and silently calling the mark a
        # cost is how two figures end up answering one question.
        mark = Decimal(0) if opening <= 0 else (
            None if lot.opening_cost_per_share is None
            else Decimal(str(lot.opening_cost_per_share))
        )
        shares, cost = _walk(opening, mark, mine, after)

        if abs(shares - target) > SHARE_EPS:
            raise RebuildRejected(
                f"{ticker} would end at {shares} shares but "
                f"--expected-shares says {target}. Nothing was written."
            )
        if shares > 0 and cost is None and lot.avg_cost_source in (None, "recorded"):
            raise RebuildRejected(
                f"{ticker} still holds {shares} shares carried in from "
                "January, but the lot records no year-start price and no "
                "broker-checked basis, so there is nothing to value them "
                "at. Nothing was written."
            )

        lot.current_shares = float(shares)
        lot.status = LotStatus.closed if shares <= 0 else LotStatus.active
        basis = _settle_basis(lot, ticker=ticker, shares=shares, cost=cost)
        session.add(lot)
        # The stored opening has to be the one the holdings add up from.
        # Reported rather than asserted: `shares` was accumulated from these
        # three parts, so comparing them would pass under any
        # implementation. What it does catch is the threshold above being
        # loosened -- then the written opening and this one part company.
        # WHERE the year-start count ended up, not just what it was. It
        # lives in one of three places and the report has to name which:
        # lots.opening_shares when that pair is complete, annual_baselines
        # when the lot has one, and nowhere yet when seed_annual_baselines
        # still has to fetch the close. The first version of this line
        # always read lots.opening_shares and so declared every lot whose
        # fact lives in the baseline table "DOES NOT ADD UP" -- a true
        # divergence between two numbers, reported as if one were wrong.
        stored_in = "nowhere yet (seed_annual_baselines)"
        stored = None
        if lot.opening_cost_per_share is not None and (lot.opening_shares or 0) > 0:
            stored_in = "lots.opening_shares"
            stored = Decimal(str(lot.opening_shares))
        else:
            kept = session.exec(
                select(AnnualBaseline).where(
                    AnnualBaseline.lot_id == lot.id,
                    AnnualBaseline.as_of_date == date(start.year, 1, 1),
                )
            ).first()
            if kept is not None:
                stored_in = "annual_baselines"
                stored = Decimal(str(kept.shares))
        plan.ending[ticker] = (
            shares, basis, opening, stored, stored_in, net_window, net_after,
        )
        _check_anchors(
            ticker=ticker, opening=opening, mine=mine,
            anchors=anchors, plan=plan,
        )

    session.flush()
    if write:
        session.commit()
    else:
        session.rollback()
    return plan


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    for name in (".env", ".env.prod"):
        path = _BACKEND / name
        if not path.exists():
            continue
        found = re.search(
            r"^DATABASE_URL=(.+)$", io.open(path, encoding="utf-8-sig").read(), re.M
        )
        if found:
            return found.group(1).strip()
    raise SystemExit(
        "DATABASE_URL is not set and backend/.env has no line for it. "
        "Refusing to guess -- a localhost fallback here would make a dry "
        "run against the wrong database look exactly like the right one."
    )


def describe_database(url: str) -> str:
    """Host and database only. Never the password."""
    found = re.match(r"^[^:]+://(?:[^@/]*@)?([^/?]+)/([^?]+)", url)
    return f"{found.group(1)}/{found.group(2)}" if found else "unparseable URL"


def main(argv: Optional[list] = None) -> int:
    # pytest captures stdout, so an encoding failure never shows up in the
    # tests -- and the owner runs this on a Windows console whose default
    # codepage cannot hold the note this writes.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Rebuild RH QQQ/VOO trades from Robinhood activity CSVs."
    )
    parser.add_argument("--user-id", required=True)
    parser.add_argument(
        "--ticker", action="append", required=True,
        help="Ticker to rebuild in the RH account. Repeat for several. "
             "Only these are touched; everything else in the CSV is "
             "ignored, so a ticker left out is silently not rebuilt.",
    )
    parser.add_argument(
        "--csv", action="append", required=True,
        help="Robinhood activity export. Repeat for several; they may overlap.",
    )
    parser.add_argument(
        "--opening", required=True,
        help="TICKER=shares each lot held on January 1, e.g. "
             "QQQ=22.005151,VOO=21.128041. Take these from the JANUARY "
             "statement -- not from lots.opening_shares or "
             "annual_baselines, which are what this checks.",
    )
    parser.add_argument(
        "--expected-shares", required=True,
        help="TICKER=shares pairs each lot must END at, e.g. "
             "QQQ=36.680204,VOO=35.883728. Take these from the broker's "
             "latest statement, never from a previous run of this script.",
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    try:
        tickers = tuple(dict.fromkeys(t.strip().upper() for t in args.ticker))
        csv_trades, anchors = read_csv_activity(args.csv, tickers)
        openings = parse_share_pairs(args.opening, "--opening", tickers)
        expected = parse_share_pairs(
            args.expected_shares, "--expected-shares", tickers
        )
    except CsvUnusable as exc:
        raise SystemExit(str(exc)) from exc

    url = _database_url()
    print(f"database: {describe_database(url)}")

    try:
        engine = create_engine(url)
        with Session(engine) as session:
            # Printed before anything is decided. Two databases that both
            # answer produce identical output otherwise, and "which one am I
            # on" cannot be settled by this script's own findings.
            total = len(session.exec(select(Trade)).all())
            print(f"trades in this database: {total}")
            print("")
            try:
                plan = rebuild(
                    session,
                    user_id=args.user_id,
                    csv_trades=csv_trades,
                    anchors=anchors,
                    openings=openings,
                    expected_shares=expected,
                    tickers=tickers,
                    write=args.write,
                )
            except RebuildRejected as exc:
                session.rollback()
                raise SystemExit(str(exc)) from exc
    except OperationalError as exc:
        raise SystemExit(f"could not reach {describe_database(url)}: {exc}") from exc

    print(f"window: {plan.window_start} .. {plan.window_end}  "
          f"(trades after {plan.window_end} were left alone)")
    Counter = collections.Counter
    gone = Counter(plan.removing) - Counter(plan.inserting)
    new = Counter(plan.inserting) - Counter(plan.removing)
    differ = sum(gone.values()) + sum(new.values())
    print(f"removing {len(plan.removing)} rows, inserting {len(plan.inserting)}"
          f" -- of which {differ} differ")
    print("")
    print("lots created:")
    for ticker, status in plan.created or []:
        print(f"   {ticker:<5} new {status} lot")
    if not plan.created:
        print("   none")
    print("")
    print("opening balance:")
    if plan.opening_moves:
        for table, ticker, old, new in plan.opening_moves:
            print(f"   {table:<18} {ticker:<5} {old} -> {new}")
    else:
        print("   unchanged")
    print("")
    print("broker-published share counts (dividend record dates):")
    for ticker, when, stated, held, delta in plan.anchors:
        flag = "ok" if abs(delta) <= SHARE_EPS else "**MISMATCH**"
        print(f"   {ticker:<5} {when}  broker {stated:>12}  rebuilt "
              f"{held:>12}  {delta:+.6f}  {flag}")
    print("")
    print("ending state:")
    for ticker, row in plan.ending.items():
        shares, basis, opening, stored, stored_in, window, after = row
        total = opening + window + after
        agrees = "ok" if abs(total - shares) <= OPENING_EPS else "**DOES NOT ADD UP**"
        if stored is None:
            kept = "not stored yet"
        elif abs(stored - opening) <= OPENING_EPS:
            kept = f"matches {stored_in}"
        else:
            kept = f"**{stored_in} says {stored}**"
        print(f"   {ticker:<5} shares {shares}  basis: {basis}")
        print(f"         opening {opening} + window {window} + after "
              f"{after} = {total}  {agrees}; {kept}")

    if not args.write:
        print("")
        print("Nothing was written. Re-run with --write to commit.")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    raise SystemExit(main())

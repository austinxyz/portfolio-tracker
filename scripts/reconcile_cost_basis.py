"""Reconcile every active lot's avg_cost against the broker.

NEVER WRITES TO THE DATABASE. `--emit-template` writes one CSV to a path
you name, and refuses to overwrite; nothing else touches the filesystem.

WHY THIS EXISTS. `migrate_from_markdown` copies `AvgCost` verbatim out of
positions.md into `lots.avg_cost`, and the transactions it imports are
written as `trades` rows rather than replayed through `record_trade` -- the
one code path that maintains an average. So the average is frozen at
whatever the markdown said, while the trade history beside it keeps growing.

On production this had already gone wrong without a symptom. VOO carried
$478.30 against the broker's $599.92 across 33.05 shares, overstating
unrealised P&L by about $4,000; QQQ was $455.27 against $585.36, another
$4,400. Eight months of buys at 577-742 had never reached either average.
Nothing on any screen could have shown this: the arithmetic downstream is
correct, the percentages are unremarkable for an index fund, and the only
disagreement is with a number held at the brokerage.

Hence a report to be read next to the broker's own screen, one account at a
time. It writes nothing. Repairing what it finds is a separate decision --
see change 12a, `acquisition-cost-import`, which takes THIS sheet as its
input -- it does not wait on a 1099. The tax-basis half is 12b.

Two things this deliberately refuses to do:

  * treat a missing avg_cost as zero. The application does exactly that
    (`shares * (avg_cost or 0)`), which makes unrealised equal the entire
    market value. Repeating it here would hide the very lots most worth
    looking at.

  * print without naming the database. A reconciliation of the local docker
    container is indistinguishable from one of production -- same columns,
    same plausible figures -- and this script's whole output is a set of
    numbers someone is about to act on.

Run:  cd backend && uv run python ../scripts/reconcile_cost_basis.py
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

# Before importing app.*, and the placement is the point. Running this file
# directly puts scripts/ on sys.path and NOT the working directory, so
# `import app.models` fails even when invoked from backend/ exactly as the
# docstring says. A script in this repository shipped with that defect and
# 28 green tests, every one of them routed through a conftest that had
# already repaired sys.path.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# Caught, because the bare ModuleNotFoundError names the wrong culprit. Run
# this from frontend/ -- or anywhere that is not a uv project -- and
# `uv run python` hands back a bare interpreter, so the import dies on
# "No module named 'sqlmodel'". That reads as a broken install of a package
# that is in fact installed; the working directory is what is wrong, and
# nothing in the original message points there.
try:
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session, create_engine, select

    from app.models import Account, Lot, LotStatus, Price, Trade, TradeAction
except ImportError as exc:  # pragma: no cover - exercised via reload in tests
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/reconcile_cost_basis.py\n\n"
        "Run from anywhere else, `uv run` finds no project and gives you a "
        "bare interpreter with none of these dependencies."
    ) from exc

_SHARE_EPS = 1e-6

BROKER_COLUMNS = ("ticker", "account", "broker_avg_cost")

#: Optional fourth column. Sheets already in the owner's hands do not carry
#: it, so it is never required -- but when it is there it is the only share
#: count on this report that did not come from `positions.md`.
BROKER_SHARES_COLUMN = "broker_shares"

#: Optional fifth column: where each row's figure came from. Missing means
#: `broker_sheet`, because filling this sheet by hand means reading the
#: broker's own screen. `computed_holdings` is never defaulted to -- that one
#: is computed from a holdings export and is DELIBERATELY unequal to what the
#: screen says, so assuming it could be verified there would mislead.
BROKER_SOURCE_COLUMN = "basis_source"

#: The subset of lots.avg_cost_source a reconciliation sheet can name. The
#: other two (`markdown`, `recorded`) describe values this application
#: produced; a sheet cannot claim them.
BROKER_SOURCE_VALUES = ("broker_sheet", "computed_holdings")

DEFAULT_BROKER_SOURCE = "broker_sheet"


class BrokerCostsUnusable(Exception):
    """The sheet of broker averages cannot be trusted as given."""


def read_broker_costs(path) -> dict[tuple[str, str], float]:
    """`{(ticker, account): average}` from a three-column CSV.

    Keyed on the PAIR. The same ticker sits in several accounts at genuinely
    different averages -- KWEB in two on production, PLTR at 31.52 in one
    and 134.17 in another -- so a ticker-only key would apply one account's
    cost to another's shares and produce a confident wrong answer.
    """
    # PowerShell hands `~` to a native exe unexpanded and Path does not
    # expand it either, so without this the guard below fires naming a file
    # that is really there, and nothing in the message points at the shell.
    csv_path = Path(path).expanduser()
    if not csv_path.exists():
        raise BrokerCostsUnusable(f"no broker costs file at {csv_path}")

    return _read_broker_columns(path, ("broker_avg_cost",))["broker_avg_cost"]


def read_broker_shares(path) -> dict[tuple[str, str], float]:
    """`{(ticker, account): shares}` from the OPTIONAL fourth column.

    A sheet without the column yields `{}`, and an empty cell yields no
    entry -- never 0.0. The distinction is the whole value of the column:
    zero shares is a finding, "nobody supplied a count" is not, and a
    reader that collapsed them would report every unfilled row as a lot
    whose shares had all vanished.
    """
    return _read_broker_columns(path, (BROKER_SHARES_COLUMN,))[BROKER_SHARES_COLUMN]


def read_broker_basis_sources(path) -> dict[tuple[str, str], str]:
    """`{(ticker, account): source}` from the OPTIONAL fifth column.

    Every row keyed by the sheet gets an entry, defaulted rather than
    omitted: a row that is in the sheet but has no stated provenance is not
    "unknown", it is the ordinary case of somebody reading the broker's
    screen. Omitting it would push that decision downstream, where the
    writer would have to invent the same default with less context.
    """
    rows = _read_broker_text_column(path, BROKER_SOURCE_COLUMN)
    out: dict[tuple[str, str], str] = {}
    for key, value in rows.items():
        source = value or DEFAULT_BROKER_SOURCE
        if source not in BROKER_SOURCE_VALUES:
            raise BrokerCostsUnusable(
                f"{key[0]} in {key[1]}: {BROKER_SOURCE_COLUMN} is {source!r}, "
                f"which this sheet cannot claim. Allowed: "
                f"{', '.join(BROKER_SOURCE_VALUES)}. "
                "(`markdown` and `recorded` describe figures this application "
                "produced, not ones read off a broker.)"
            )
        out[key] = source
    return out


def broker_inputs(path) -> tuple[dict[tuple[str, str], float], dict[tuple[str, str], float]]:
    """Both columns of one sheet, so `--broker-costs` cannot forward half of it.

    One pass, one duplicate check. Reading the file twice would let the two
    halves of a single run disagree about which rows the sheet even has.
    """
    got = _read_broker_columns(path, ("broker_avg_cost", BROKER_SHARES_COLUMN))
    return got["broker_avg_cost"], got[BROKER_SHARES_COLUMN]


def _read_broker_text_column(path, column: str) -> dict[tuple[str, str], str]:
    """One text column, with an entry for EVERY row the sheet keys.

    Unlike the numeric readers, a blank cell yields an empty string rather
    than no entry, and a sheet lacking the column yields every key mapped to
    "". The caller decides what blank means; here it stays a row that exists.
    """
    return _read_broker_columns(path, (), text_columns=(column,))[column]


def _read_broker_columns(
    path, columns: tuple[str, ...], text_columns: tuple[str, ...] = ()
) -> dict[str, dict[tuple[str, str], object]]:
    """The named columns, each keyed on the lot.

    Every reader comes through here rather than parsing the file itself. The
    key, the duplicate check and the blank-is-not-zero rule are one
    implementation: this repository has twice shipped a second matcher that
    disagreed with the first, each half tested and green.

    `broker_avg_cost` is required by `BROKER_COLUMNS`; any column outside
    that tuple is optional and simply yields `{}` when the sheet lacks it.
    """
    csv_path = Path(path).expanduser()
    if not csv_path.exists():
        raise BrokerCostsUnusable(f"no broker costs file at {csv_path}")

    import csv

    out: dict[str, dict[tuple[str, str], object]] = {
        c: {} for c in columns + text_columns
    }
    seen: set[tuple[str, str]] = set()
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        missing = [c for c in BROKER_COLUMNS if c not in fields]
        if missing:
            raise BrokerCostsUnusable(
                f"{csv_path} is missing column(s): {', '.join(missing)}. "
                f"Expected a header of: {', '.join(BROKER_COLUMNS)}"
            )
        present = [c for c in columns if c in fields]
        present_text = [c for c in text_columns if c in fields]
        if not present and not present_text and not text_columns:
            return out
        for line_no, row in enumerate(reader, start=2):
            key = (row["ticker"].strip(), row["account"].strip())
            if key in seen:
                # Two rows for one lot means the sheet disagrees with
                # itself. Keeping either silently picks a figure nobody
                # chose, and this whole exercise exists because a figure
                # nobody checked went unnoticed for months.
                #
                # The columns being read are named: a run after the share
                # count that says "different costs" sends the owner to a
                # column that may well agree, and the row they need to fix
                # is not the one they would go looking at.
                # Every column being read is named, text ones included. A
                # run after the provenance that says it was reading
                # `broker_avg_cost` sends the owner to a column that may
                # well agree, and the row they need to fix is not the one
                # they would go looking at.
                raise BrokerCostsUnusable(
                    f"{csv_path} line {line_no}: {key[0]} in {key[1]} appears "
                    f"twice. Reading {', '.join(present + present_text)}; "
                    "resolve the duplicate in the sheet."
                )
            seen.add(key)
            for column in present:
                raw = (row[column] or "").strip().replace("$", "").replace(",", "")
                if not raw:
                    continue  # A blank cell is "not filled in yet", not zero.
                try:
                    out[column][key] = float(raw)
                except ValueError as exc:
                    raise BrokerCostsUnusable(
                        f"{csv_path} line {line_no}: {raw!r} is not a number "
                        f"in {column}"
                    ) from exc
            for column in text_columns:
                # Every keyed row, present column or not: a text column
                # describes rows, and a row missing from the result would be
                # indistinguishable from a row missing from the sheet.
                out[column][key] = (
                    (row.get(column) or "").strip() if column in present_text else ""
                )
    return out


def explain_connection_failure(url: str, exc: Exception) -> str:
    """Say which database was tried, and the two things that fix it.

    The raw SQLAlchemy failure is forty lines ending in pool/base.py and
    names neither. It matters here because DATABASE_URL falls back to
    backend/.env when unset -- so opening a new shell silently redirects a
    production reconciliation at the local container, and the only symptom
    is a refused connection to a port the reader never chose.
    """
    return (
        f"cannot connect to {describe_database(url)}\n\n"
        f"  {exc.__class__.__name__}: {str(exc).splitlines()[0][:160]}\n\n"
        "DATABASE_URL decides which database this reads, and falls back to "
        "backend/.env\nwhen it is not set -- which points at the local "
        "container, not production.\n\n"
        "  production:  $env:DATABASE_URL = \"<the Supabase URL>\"\n"
        "  local:       docker start stock-positions-db\n"
    )


def emit_template(rows: "list[LotReconciliation]") -> str:
    """The sheet to fill in, generated rather than transcribed.

    Written through the csv module and read back through it, so the two
    halves cannot disagree about quoting or about the header. They must
    agree on the key: an account name that round-trips wrong comes back
    unmatched, and unmatched is indistinguishable from a row the reader
    simply has not filled in yet -- the lot would drop silently out of the
    measurement.
    """
    import csv
    import io as _io

    buf = _io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(BROKER_COLUMNS)
    for r in rows:
        writer.writerow([r.ticker, r.account, ""])
    return buf.getvalue()


@dataclass(frozen=True)
class LotReconciliation:
    """One row of the report. Every money field is Optional on purpose."""

    account: str
    ticker: str
    shares: float
    avg_cost: Optional[float]
    cost_basis: Optional[float]
    price: Optional[float]
    market_value: Optional[float]
    unrealized: Optional[float]
    #: Shares the recorded history accounts for: the opening balance plus
    #: buys, less sells. Differs from `shares` when the imported position
    #: row and the imported transactions disagree.
    shares_from_history: float
    share_gap: float
    #: Whether anything was ever recorded for this lot -- an opening balance
    #: or a trade. Kept apart from `share_gap` because "nothing was
    #: recorded" and "the record contradicts the balance" are different
    #: findings, and folding them together lights the warning on every
    #: unimported lot until nobody reads it.
    has_history: bool
    #: The broker's own average, when a sheet supplied one for this lot.
    #: None means nobody has checked it yet -- never "it agrees".
    broker_avg_cost: Optional[float] = None
    #: Invented gain: shares x (broker's average - ours). Positive means the
    #: application reports more profit than the shares actually made.
    overstatement: Optional[float] = None
    #: The broker's own share count, when a sheet supplied one. None means
    #: nobody supplied one -- never "the counts agree".
    broker_shares: Optional[float] = None
    #: broker's count - ours. None when no count was supplied; 0.0 when one
    #: was supplied and matched, which is a different statement.
    share_disagreement: Optional[float] = None

    @property
    def dollars_per_unit_of_cost(self) -> float:
        """What $1 of error in avg_cost is worth on this lot.

        The reader is comparing averages against a brokerage by eye, and
        needs to know which disagreements matter. A cent out on 33 shares is
        noise; a dollar out on 3,000 is not.
        """
        return self.shares


def describe_database(url: str) -> str:
    """`host/database`, with the credentials removed.

    Never the whole URL: this string is printed, and the URL carries a
    password.
    """
    parts = urlsplit(url)
    if not parts.hostname:
        # sqlite and other file-backed URLs. Rendering the absent host as
        # "?" put a question mark in front of the one line whose whole job
        # is to remove doubt about which database was read.
        return parts.path or url
    host = parts.hostname
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{host}{parts.path or ''}"


def _history_shares(session: Session, lot: Lot) -> tuple[float, bool]:
    """Shares the record accounts for, and whether there is any record."""
    trades = session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()
    opening = float(lot.opening_shares or 0)
    net = opening
    for t in trades:
        net += t.shares if t.action == TradeAction.buy else -t.shares
    return net, bool(trades) or opening != 0


def _latest_price(session: Session, ticker: str) -> Optional[float]:
    row = session.exec(
        select(Price).where(Price.ticker == ticker).order_by(Price.as_of_date.desc())
    ).first()
    return float(row.price) if row is not None else None


def build_report(
    session: Session,
    user_id: str,
    broker_costs: Optional[dict[tuple[str, str], float]] = None,
    broker_shares: Optional[dict[tuple[str, str], float]] = None,
) -> list[LotReconciliation]:
    names = {
        a.id: a.name
        for a in session.exec(select(Account).where(Account.user_id == user_id)).all()
    }
    lots = session.exec(
        select(Lot).where(Lot.user_id == user_id, Lot.status == LotStatus.active)
    ).all()

    rows: list[LotReconciliation] = []
    for lot in lots:
        shares = float(lot.current_shares)
        # `is not None`, never `or 0`. A lot with no recorded average has an
        # UNKNOWN cost, and calling it zero turns the whole market value
        # into gain -- the single most misleading row this report could
        # print, on exactly the lots that most need attention.
        avg_cost = None if lot.avg_cost is None else float(lot.avg_cost)
        cost_basis = None if avg_cost is None else shares * avg_cost

        price = _latest_price(session, lot.ticker)
        market_value = None if price is None else shares * price
        unrealized = (
            None
            if market_value is None or cost_basis is None
            else market_value - cost_basis
        )

        account_name = names.get(lot.account_id, "?")
        # `.get`, and absent stays None. Defaulting an unlisted lot to
        # "agrees" would let the total silently speak for lots nobody
        # looked at -- the same shape as the bug being measured.
        broker = (broker_costs or {}).get((lot.ticker, account_name))
        overstatement = (
            None if broker is None or avg_cost is None else shares * (broker - avg_cost)
        )

        # Same rule as the cost column above, on a different column: absent
        # is unknown, not "they match". A supplied count that happens to
        # match yields 0.0, which says something absence cannot.
        broker_count = (broker_shares or {}).get((lot.ticker, account_name))
        # Same tolerance as `share_gap` below, for the same reason: both
        # sides are floats and real counts are fractional, so without it the
        # report prints a disagreement whose own figure reads as 0.0000.
        share_disagreement = None
        if broker_count is not None:
            raw_gap = broker_count - shares
            share_disagreement = 0.0 if abs(raw_gap) < _SHARE_EPS else raw_gap

        history, has_history = _history_shares(session, lot)
        gap = (shares - history) if has_history else 0.0
        rows.append(
            LotReconciliation(
                account=account_name,
                ticker=lot.ticker,
                shares=shares,
                avg_cost=avg_cost,
                cost_basis=cost_basis,
                price=price,
                market_value=market_value,
                unrealized=unrealized,
                shares_from_history=history,
                share_gap=0.0 if abs(gap) < _SHARE_EPS else gap,
                has_history=has_history,
                broker_avg_cost=broker,
                overstatement=overstatement,
                broker_shares=broker_count,
                share_disagreement=share_disagreement,
            )
        )

    # One brokerage screen at a time, which is how the comparison is
    # actually performed.
    rows.sort(key=lambda r: (r.account, r.ticker))
    return rows


def _money(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:,.2f}"


def format_report(
    rows: list[LotReconciliation],
    database: str,
    broker_costs: Optional[dict[tuple[str, str], float]] = None,
) -> str:
    measured = [r for r in rows if r.overstatement is not None]
    out: list[str] = []
    out.append(f"cost-basis reconciliation — read only, nothing was written")
    out.append(f"database: {database}")
    out.append("")
    out.append(
        "Compare `avg_cost` against the broker's own average cost. `$/1.00` is "
        "what one dollar of\ndisagreement is worth on that lot, so start at the "
        "top of it."
    )
    out.append("")

    account = None
    for r in rows:
        if r.account != account:
            account = r.account
            out.append("")
            out.append(f"## {account}")
            out.append(
                f"{'ticker':<8} {'shares':>12} {'avg_cost':>11} {'cost':>13} "
                f"{'price':>10} {'value':>13} {'unrealised':>13} {'$/1.00':>9}  broker?"
            )
        flag = ""
        if r.avg_cost is None:
            flag = "  ← no cost recorded"
        if r.share_disagreement:
            # The direction is a word. A signed count reads as "off by
            # three" either way, and which side holds the extra shares is
            # the entire finding: more at the broker means shares this
            # application does not know about.
            side = "more" if r.share_disagreement > 0 else "fewer"
            flag += (
                f"  ← broker counts {r.broker_shares:,.4f}, "
                f"{abs(r.share_disagreement):,.4f} {side} at the broker"
            )
        if not r.has_history:
            flag += "  ← no history recorded for this lot"
        elif r.share_gap:
            flag += f"  ← {r.share_gap:+.4f} shares no trade explains"
        out.append(
            f"{r.ticker:<8} {r.shares:>12,.4f} {_money(r.avg_cost):>11} "
            f"{_money(r.cost_basis):>13} {_money(r.price):>10} "
            f"{_money(r.market_value):>13} {_money(r.unrealized):>13} "
            f"{r.dollars_per_unit_of_cost:>9,.2f} "
            f"{_money(r.broker_avg_cost) if broker_costs else '______':>10}"
            # Direction as a word here too, for the same reason as the
            # headline: half these rows are negative on real data, and a
            # signed number beside "invented" reads as invented either way.
            f"{'  ' + _money(abs(r.overstatement)) + (' invented' if r.overstatement > 0 else ' missing') if r.overstatement else ''}"
            f"{flag}"
        )

    priced = [r for r in rows if r.unrealized is not None]
    unknown = [r for r in rows if r.avg_cost is None]
    out.append("")
    out.append(f"{len(rows)} active lots, {len(priced)} with both a cost and a quote.")
    if unknown:
        out.append(
            f"{len(unknown)} carry NO recorded cost. Their unrealised is not "
            "shown as 0 here, but the\napplication reports it as the whole "
            "market value."
        )
    if measured:
        # A total is meaningful now and was not before. Until a broker
        # figure arrived every unrealised number here was suspect, and
        # summing suspicions produces something that invites trust it has
        # not earned. These are measured differences.
        total = sum(r.overstatement for r in measured)
        out.append("")
        # The direction is named, not signed. "OVERSTATED BY -35,418.82"
        # shipped on the first real run: a label true for only half its
        # range, printed on the one line the reader takes away. It is not an
        # exotic half either -- EBAY alone understates by $43,641 and
        # outweighs everything on the other side.
        if abs(total) < 0.005:
            out.append(
                f"The two sides agree across {len(measured)} of {len(rows)} lots."
            )
        else:
            word = "OVERSTATED" if total > 0 else "UNDERSTATED"
            out.append(
                f"{word} BY {abs(total):,.2f} across {len(measured)} of "
                f"{len(rows)} lots."
            )
            out.append(
                "Overstated is invented gain: profit the console reports "
                "beyond what the shares\nmade. Understated is the reverse -- "
                "real gain it is not showing you."
            )
        if len(measured) < len(rows):
            # Only when some are. Printed unconditionally, it told the run
            # that confirmed every lot agreed to beware of lots nobody had
            # checked -- of which there were none.
            out.append(
                "The unmeasured lots are NOT agreement -- nobody supplied a "
                "figure for them."
            )
    else:
        out.append(
            "Totals are deliberately absent: a sum over averages that are the "
            "thing under\nsuspicion would be a number to trust, and there is "
            "nothing yet to trust.\nPass --broker-costs to measure instead."
        )
    return "\n".join(out)


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / "backend" / ".env")
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit(
            "DATABASE_URL is not set. Set it to the database you mean to "
            "reconcile -- and read the line this script prints back, because "
            "a report of the wrong database looks exactly like a report of "
            "the right one."
        )
    return url


def main(argv: Optional[list[str]] = None) -> int:
    # Explicit, because the account names and the em dashes below are not
    # cp1252 and this runs on a Windows console. Without it the failure is a
    # UnicodeEncodeError raised from print -- after all the work is done, so
    # it reads as a query problem rather than a terminal one.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description=(
            "Reconcile each active lot's avg_cost against the broker. Reads "
            "the database and writes nothing."
        )
    )
    parser.add_argument(
        "--user-id",
        default=os.environ.get("RECONCILE_USER_ID", "owner"),
        help="user_id whose lots to reconcile (default: owner)",
    )
    parser.add_argument(
        "--emit-template",
        metavar="CSV",
        default=None,
        help=(
            "Write a ticker,account,broker_avg_cost sheet covering every "
            "active lot, with the cost column blank, and exit. Generated "
            "from the database so the keys cannot be mistyped."
        ),
    )
    parser.add_argument(
        "--broker-costs",
        default=None,
        metavar="CSV",
        help=(
            "CSV of ticker,account,broker_avg_cost. Supplying it turns the "
            "worksheet into a measurement: each listed lot gets its "
            "overstatement, and the run gets a total."
        ),
    )
    args = parser.parse_args(argv)

    broker_costs = None
    broker_shares = None
    if args.broker_costs:
        try:
            broker_costs, broker_shares = broker_inputs(args.broker_costs)
        except BrokerCostsUnusable as exc:
            raise SystemExit(str(exc)) from exc

    url = _database_url()
    try:
        engine = create_engine(url)
        with Session(engine) as session:
            rows = build_report(
                session,
                user_id=args.user_id,
                broker_costs=broker_costs,
                broker_shares=broker_shares,
            )
    except OperationalError as exc:
        raise SystemExit(explain_connection_failure(url, exc)) from exc

    if args.emit_template:
        target = Path(args.emit_template).expanduser()
        if target.exists():
            # Never silently. Half a filled-in sheet is hours of reading a
            # brokerage screen, and this flag's whole purpose is to be run
            # before that work rather than after it.
            raise SystemExit(
                f"{target} already exists. Refusing to overwrite it -- if it "
                "is a sheet you have started filling in, that work is not "
                "recoverable. Delete or rename it first."
            )
        target.write_text(emit_template(rows), encoding="utf-8")
        print(f"wrote {len(rows)} lots to {target}")
        print(f"read from {describe_database(url)}")
        return 0

    print(format_report(rows, describe_database(url), broker_costs=broker_costs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

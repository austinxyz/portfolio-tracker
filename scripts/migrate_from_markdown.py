"""One-time import of rwh-overlay's data/positions.md + data/transactions.md
into the stock-positions Supabase schema. See spec §7.

This is NOT called by the running app. Run it by hand against a staging DB,
eyeball the printed summary against positions.md's own numbers, and only
then proceed to the parallel-run phase (Task 9's plan).

Format notes (see task-8-report.md for the full writeup):
  - The real rwh-overlay files use Chinese headers ("账户" not "Account",
    "Avg Cost" with a space) and $/~ prefixed money values, and positions.md
    contains THREE separate tables (Active / Closed / ETF 赛道仓位) while
    transactions.md has a documentation-only table before the real one. The
    parsing below is written to tolerate both the brief's simplified fixture
    and the real files.
"""
import argparse
import sys
from datetime import date
from pathlib import Path

# Put backend/ on the path before importing from it. Run directly,
# sys.path[0] is scripts/, so `import app.models` finds nothing — and the
# tests never caught that, because conftest.py sets the path up for them
# first. The documented invocation failed on its first real use with a
# green suite behind it.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlmodel import Session, create_engine, select

from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction

class AlreadyImported(RuntimeError):
    """Raised when the target database already holds this user's lots.

    Its own type rather than a bare RuntimeError so main() can report the
    gate without also swallowing unrelated failures that happen to be
    RuntimeErrors.
    """


OPENING_BALANCE_MARKER = "Jan1开盘余额"

# Header aliases: real-file header -> canonical name used by this script.


# Extracted to markdown_tables so closed_positions can parse the same
# tables without importing this module (which pulls in SQLModel and app.*).
# Re-bound under the original names: every use below and in the 28 existing
# tests refers to them unqualified.
from markdown_tables import (  # noqa: E402
    _find_all_tables,
    _find_table,
    _parse_date,
    _parse_money,
    _parse_optional_money,
    _parse_tables,
)




def _get_or_create_account(session: Session, user_id: str, name: str) -> tuple[Account, bool]:
    """Returns (account, created) — created is True only if a new row was
    inserted. Callers use the returned flag to count new accounts instead of
    running a separate pre-check query (which was previously done only in
    the positions loop, silently under-counting accounts first encountered
    via a transactions-only stub lot).
    """
    account = session.exec(
        select(Account).where(Account.user_id == user_id, Account.name == name)
    ).first()
    if account is not None:
        return account, False

    # tax_type unknown from positions.md; "Roth" in the account name is a
    # strong hint (Roth IRA / Spouse Roth IRA are Roth IRAs -> tax_free).
    # Everything else defaults to taxable and should be corrected by hand
    # after migration if wrong (e.g. a traditional/tax-deferred account).
    tax_type = TaxType.tax_free if "roth" in name.lower() else TaxType.taxable
    account = Account(user_id=user_id, name=name, tax_type=tax_type)
    session.add(account)
    session.flush()
    return account, True


def _refuse_if_already_imported(session: Session, user_id: str) -> None:
    """Stop a second import in its tracks.

    Keyed on lots, not accounts. Creating the accounts first over MCP is the
    bootstrap README recommends, so an account-based check would refuse the
    documented path on a database that is otherwise empty. A lot is what
    proves the import itself has already run.

    Scoped to one user_id: local and production run under different ones, and
    a run under a fresh id is a fresh import rather than a duplicate.
    """
    existing = session.exec(select(Lot).where(Lot.user_id == user_id)).first()
    if existing is None:
        return
    raise AlreadyImported(
        f"user {user_id!r} already has lots in this database; importing again "
        f"would duplicate them, and there is no delete endpoint to undo it. "
        f"Pass --force if you are sure, or use --dry-run to look without writing."
    )


def migrate(
    session: Session,
    user_id: str,
    positions_path: Path,
    transactions_path: Path,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Import positions.md + transactions.md into the schema.

    `dry_run` takes the *same* path as a real run and rolls back at the end
    rather than skipping the writes. Skipping would leave unique-constraint
    and foreign-key failures invisible until the real run — which is exactly
    when there is no longer a dry run available to catch them. The two modes
    diverge on one line, so they cannot drift apart.

    This matters more than usual here: the repo has no delete endpoint, so a
    bad import can only be undone in the SQL editor. For the same reason a
    second run is refused unless `force` is set — nothing here is idempotent,
    so running twice doubles the lots and trades.
    """
    if not dry_run and not force:
        _refuse_if_already_imported(session, user_id)

    position_tables = _parse_tables(positions_path.read_text(encoding="utf-8"))
    # "Status" is required (not just Ticker/Account/Shares/AvgCost) so this
    # merges the Active Positions + ETF 赛道仓位 tables (both real current
    # holdings, both carry Status) while excluding the Closed Positions
    # table, which has no Status column. See _find_all_tables docstring.
    positions_rows = _find_all_tables(
        position_tables, {"Ticker", "Account", "Shares", "AvgCost", "Status"}
    )

    transaction_tables = _parse_tables(transactions_path.read_text(encoding="utf-8"))
    transactions_rows = _find_table(
        transaction_tables, {"Date", "Ticker", "Account", "Action", "Shares", "Price"}
    )

    lots_by_key: dict[tuple[str, str], Lot] = {}
    accounts_seen: dict[str, str] = {}
    opening_rows_absorbed = 0
    accounts_created = 0
    skipped_zero_share_positions = 0
    for row in positions_rows:
        ticker = row["Ticker"]
        account_name = row["Account"]
        shares = float(row["Shares"])
        if shares == 0:
            # Watch-list / fully-closed rows in the real file carry 0 shares
            # and aren't real lots to migrate.
            skipped_zero_share_positions += 1
            continue

        account, created = _get_or_create_account(session, user_id, account_name)
        accounts_seen[account.name] = account.tax_type.value
        if created:
            accounts_created += 1

        status_raw = row.get("Status", "Active").strip().lower()
        status = LotStatus.active if status_raw == "active" else LotStatus.closed

        lot = Lot(
            user_id=user_id,
            account_id=account.id,
            ticker=ticker,
            current_shares=shares,
            avg_cost=_parse_money(row["AvgCost"]),
            # Transcribed out of the AvgCost column, which is neither an
            # acquisition cost nor a year-start mark -- 2026-08-17 established
            # it is a value frozen at whatever the markdown said while the
            # ledger beside it kept growing. 0011 pairs the value with its
            # origin so that stays visible instead of being rediscovered.
            avg_cost_source="markdown",
            status=status,
            # Each level carries whether it is actually resting at the
            # broker, and this file never says: it records the level, not
            # the order. `unknown` is the honest value -- `planned` would
            # assert a decision nobody wrote down, and the positions page
            # shows that assertion as fact. The database pairs the two, so
            # a level imported without a state is rejected outright.
            stop=(stop := _parse_optional_money(row.get("Stop"))),
            stop_order=None if stop is None else "unknown",
            target1=(target1 := _parse_optional_money(row.get("Target1"))),
            target1_order=None if target1 is None else "unknown",
            target2=(target2 := _parse_optional_money(row.get("Target2"))),
            target2_order=None if target2 is None else "unknown",
            notes=(row.get("Notes") or row.get("备注") or "").strip() or None,
        )
        session.add(lot)
        session.flush()
        lots_by_key[(ticker, account_name)] = lot

    lots_created_from_transactions = 0
    trades_created = 0
    for row in transactions_rows:
        ticker = row["Ticker"]
        account_name = row["Account"]
        key = (ticker, account_name)
        lot = lots_by_key.get(key)
        if lot is None:
            # (ticker, account) pair only shows up in transactions.md, not in
            # positions.md's Active table (e.g. a fully-closed position whose
            # lot history we still want to preserve). Create a zero-balance
            # lot to hang trades off of; current_shares/avg_cost will be
            # wrong until Task 9's runtime recompute picks it up.
            account, created = _get_or_create_account(session, user_id, account_name)
            accounts_seen[account.name] = account.tax_type.value
            if created:
                accounts_created += 1
            lot = Lot(
                user_id=user_id,
                account_id=account.id,
                ticker=ticker,
                current_shares=0,
                avg_cost=0,
                avg_cost_source="markdown",
                status=LotStatus.closed,
            )
            session.add(lot)
            session.flush()
            lots_by_key[key] = lot
            lots_created_from_transactions += 1

        note = row.get("Note", "")
        shares = float(row["Shares"])
        price = _parse_money(row["Price"])
        trade_date = _parse_date(row["Date"])
        if OPENING_BALANCE_MARKER in note:
            lot.opening_shares = shares
            lot.opening_date = trade_date
            lot.opening_cost_per_share = price
            session.add(lot)
            opening_rows_absorbed += 1
            continue

        trade = Trade(
            lot_id=lot.id,
            action=TradeAction(row["Action"].strip().lower()),
            shares=shares,
            price=price,
            fees=_parse_money(row.get("Fees", "$0.00")),
            trade_date=trade_date,
            note=note,
        )
        session.add(trade)
        trades_created += 1

    total_cost_basis = sum(l.current_shares * (l.avg_cost or 0) for l in lots_by_key.values())

    print("=== Migration summary ===")
    print(f"{accounts_created} accounts created")
    # tax_type cannot be changed after creation and there is no delete
    # endpoint, so a wrong one means SQL surgery. It goes in the output so
    # it can be checked before anything is written.
    for name in sorted(accounts_seen):
        print(f"  account {name:<15} tax_type={accounts_seen[name]}")
    print(f"{len(lots_by_key)} lots created "
          f"({len(lots_by_key) - lots_created_from_transactions} from positions.md, "
          f"{lots_created_from_transactions} from transactions.md only)")
    # Printed unconditionally: "none were skipped" and "this script does not
    # report skips" should not look the same.
    print(f"{skipped_zero_share_positions} zero-share positions.md rows skipped "
          f"(Watch/Closed with no current holding)")
    print(f"{trades_created} trades created")
    # These rows become opening_* fields instead of trades. Without the
    # count, anyone reconciling the trade total against transactions.md
    # finds a shortfall and no explanation.
    print(f"{opening_rows_absorbed} rows absorbed as opening balance "
          f"(written to opening_* rather than creating a trade)")
    print()
    for (ticker, account_name), lot in sorted(lots_by_key.items()):
        print(f"  {ticker:<6} {account_name:<15} shares={lot.current_shares:<12} "
              f"avg_cost={lot.avg_cost:<10} status={lot.status.value}")
    print()
    print(f"total cost basis (sum of current_shares * avg_cost) in new DB: ${total_cost_basis:,.2f}")
    # NOTE (intentional, documented deviation from the brief's interface
    # description): the brief's task text says to print a "yes/no" line
    # ("total market value matches positions.md: yes/no"). positions.md
    # never states a single total to diff against programmatically — it's
    # only implicit across two markdown tables' Shares x Avg Cost columns —
    # so there is nothing for this script to compare against and print
    # yes/no for without inventing a number. Printing the full per-lot
    # table above is the substitute: a human cross-checks it, line by line,
    # against positions.md's Active + ETF 赛道仓位 tables and signs off
    # manually. See task-8-report.md for the full rationale.
    print("MANUAL STEP: cross-check the per-lot table above and this total against")
    print("positions.md's Active Positions table before trusting this migration (spec §7).")

    if dry_run:
        session.flush()  # surface constraint failures before discarding
        session.rollback()
    else:
        session.commit()


def build_parser() -> argparse.ArgumentParser:
    """Command-line surface for the one-time import.

    Invoked as `cd backend && uv run python ../scripts/migrate_from_markdown.py`
    — scripts/ has no __init__.py and is not a package, so `python -m` does
    not apply, and the script imports app.models, which only resolves from
    backend's environment. Same convention as `uv run pytest ../scripts/tests`.
    """
    parser = argparse.ArgumentParser(
        description="One-time import of rwh-overlay's positions.md + transactions.md.",
    )
    parser.add_argument("--positions", type=Path, required=True, help="path to positions.md")
    parser.add_argument(
        "--transactions", type=Path, required=True, help="path to transactions.md"
    )
    parser.add_argument(
        "--user-id",
        required=True,
        help="the sub claim of the JWT this data belongs to",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build every row and print the summary, then roll back without writing",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="import even though this user already has lots (duplicates them)",
    )
    return parser


def _settings_database_url() -> str:
    """Read DATABASE_URL lazily.

    app.config raises when it is missing, by design, and the tests import
    this module without one. Kept as a seam so main() can be exercised
    without a database.
    """
    from app.config import settings

    return settings.database_url


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    engine = create_engine(_settings_database_url())
    with Session(engine) as session:
        try:
            _run(session, args)
        except AlreadyImported as exc:
            # The gate is an expected outcome, not a crash. A traceback here
            # would bury the one line that says what to do about it.
            print(f"refusing to import: {exc}")
            return 1
    return 0


def _run(session: Session, args: argparse.Namespace) -> None:
    migrate(
        session,
        user_id=args.user_id,
        positions_path=args.positions,
        transactions_path=args.transactions,
        dry_run=args.dry_run,
        force=args.force,
    )


if __name__ == "__main__":
    raise SystemExit(main())

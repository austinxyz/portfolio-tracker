from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from migrate_from_markdown import AlreadyImported, build_parser, migrate
from app.models import Account, Lot, TaxType, Trade

POSITIONS_MD = """\
| Ticker | Account | Shares | AvgCost | Status |
|--------|---------|--------|---------|--------|
| NVDA | Chase | 220.696 | 33.87 | Active |
"""

TRANSACTIONS_MD = """\
# 交易记录

| Date | Ticker | 账户 | Action | Shares | Price | Fees | Note |
|------|--------|------|--------|--------|-------|------|------|
| 2026-01-01 | NVDA | Chase | buy | 220.39748 | 188.62 | $0.00 | Jan1开盘余额(已知起点,非真实交易) |
| 2026-06-26 | NVDA | Chase | buy | 0.286 | 192.64 | $0.00 | DRIP |
"""


def _new_session() -> Session:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_migrate_creates_lot_with_opening_balance(tmp_path: Path):
    positions_path = tmp_path / "positions.md"
    positions_path.write_text(POSITIONS_MD, encoding="utf-8")
    transactions_path = tmp_path / "transactions.md"
    transactions_path.write_text(TRANSACTIONS_MD, encoding="utf-8")

    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.opening_shares == 220.39748
    assert lot.opening_cost_per_share == 188.62
    assert lot.current_shares == 220.696
    assert lot.avg_cost == 33.87
    # Transcribed verbatim out of positions.md's AvgCost column, which is
    # neither an acquisition cost nor a year-start mark -- and the whole
    # point of the source column is that the database now says so.
    assert lot.avg_cost_source == "markdown"

    trades = session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()
    assert len(trades) == 1  # only the DRIP row, not the synthetic opening-balance row
    assert trades[0].shares == 0.286


# --- Real-format coverage -------------------------------------------------
# The brief's fixture above uses simplified English headers and bare numbers.
# The real rwh-overlay files differ in ways the parser has to tolerate; each
# test below locks in one of those adaptations against regression.

REAL_STYLE_TRANSACTIONS_MD = """\
# 交易记录

| Date | Ticker | 账户 | Action | Shares | Price | Fees | Note |
|------|--------|------|--------|--------|-------|------|------|
"""


def test_positions_multi_table_merges_active_and_etf_excludes_closed(tmp_path: Path):
    """positions.md has THREE tables: Active Positions, Closed Positions, and
    ETF 赛道仓位. Active + ETF rows (both carry a Status column) should
    become lots; Closed rows (no Status column) must be excluded, not
    silently mis-tagged as Active. Also covers Chinese headers (账户) and
    $-prefixed money, and the stop/target1/target2/notes columns.
    """
    positions_md = """\
# Active Positions

| Ticker | 账户 | 类型 | Shares | Avg Cost | Entry Date | LTCG日 | Stop | Target 1 | Target 2 | Status | Notes |
| ------ | ---- | ---- | ------ | -------- | ---------- | ------ | ---- | -------- | -------- | ------ | ----- |
| NVDA | Chase | 蓝筹 | 220.696 | $33.87 | — | ✅ |  |  |  | Active | 无止损 |
| WOLF | Roth IRA | 论文 | 20 | $29.90 | 2026-04-16 | — | $51.00 | $60.00 | $70.00 | Active | some real notes |

# Closed Positions

| Ticker | 账户 | 轮次 | 类型 | Shares | Entry | Exit | Avg Cost | Avg Exit | P&L $ | P&L % | Reason | Closed Date |
|--------|------|------|------|--------|-------|------|----------|----------|-------|-------|--------|-------------|
| MP | Roth IRA | 2026-04-16 | 全平 | 45 | 2026-04-16 | 2026-07-10 | $65.19 | $52.36 | $-577 | -19.7% | reason text | 2026-07-10 |

# ETF 赛道仓位

| 赛道 | Ticker | 账户 | Shares | Avg Cost | Entry Date | 目标% | Status | 备注 |
|------|--------|------|--------|----------|------------|-------|--------|------|
| 电网储能 | GRID | Roth IRA | 14 | $193.12 | 2026-05-07 | 6.6% | Active | etf notes |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", REAL_STYLE_TRANSACTIONS_MD)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    tickers = {lot.ticker for lot in session.exec(select(Lot)).all()}
    assert "MP" not in tickers  # Closed table row must not become a lot
    assert "GRID" in tickers  # ETF 赛道仓位 table row must become a lot

    grid = session.exec(select(Lot).where(Lot.ticker == "GRID")).one()
    assert grid.current_shares == 14
    assert grid.avg_cost == 193.12

    wolf = session.exec(select(Lot).where(Lot.ticker == "WOLF")).one()
    assert wolf.stop == 51.00
    assert wolf.target1 == 60.00
    assert wolf.target2 == 70.00
    assert wolf.notes == "some real notes"


def test_money_parsing_handles_dollar_tilde_and_commas(tmp_path: Path):
    positions_md = """\
| Ticker | 账户 | Shares | Avg Cost | Status |
|--------|------|--------|----------|--------|
| EBAY | ETRADE | 2622 | ~$65.00 | Active |
| WOLF | Roth IRA | 20 | $1,302.62 | Active |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", REAL_STYLE_TRANSACTIONS_MD)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    ebay = session.exec(select(Lot).where(Lot.ticker == "EBAY")).one()
    assert ebay.avg_cost == 65.00

    wolf = session.exec(select(Lot).where(Lot.ticker == "WOLF")).one()
    assert wolf.avg_cost == 1302.62


def test_zero_share_watch_row_is_skipped(tmp_path: Path):
    positions_md = """\
| Ticker | 账户 | Shares | Avg Cost | Status |
|--------|------|--------|----------|--------|
| NVDA | Chase | 220.696 | 33.87 | Active |
| SBUX | — | 0 | 0.00 | Watch |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", REAL_STYLE_TRANSACTIONS_MD)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    tickers = {lot.ticker for lot in session.exec(select(Lot)).all()}
    assert "SBUX" not in tickers
    assert "NVDA" in tickers


def test_transaction_only_ticker_creates_stub_lot_and_counts_account(tmp_path: Path, capsys):
    """A (ticker, account) pair that only appears in transactions.md (not in
    positions.md) must still get a lot created to hang trades off of, and
    the new account it's under must be counted in the printed summary
    (regression test for the accounts_created undercount bug: previously
    only the positions.md loop counted new accounts).
    """
    positions_md = """\
| Ticker | Account | Shares | AvgCost | Status |
|--------|---------|--------|---------|--------|
| NVDA | Chase | 220.696 | 33.87 | Active |
"""
    transactions_md = """\
# 交易记录

| Date | Ticker | 账户 | Action | Shares | Price | Fees | Note |
|------|--------|------|--------|--------|-------|------|------|
| 2026-04-16 | MP | Roth IRA | buy | 45 | $62.86 | $0.00 | Fidelity CSV |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", transactions_md)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    mp_lot = session.exec(select(Lot).where(Lot.ticker == "MP")).one()
    assert mp_lot.current_shares == 0
    assert mp_lot.avg_cost == 0

    mp_trades = session.exec(select(Trade).where(Trade.lot_id == mp_lot.id)).all()
    assert len(mp_trades) == 1
    assert mp_trades[0].shares == 45

    account_names = {a.name for a in session.exec(select(Account)).all()}
    assert account_names == {"Chase", "Roth IRA"}

    captured = capsys.readouterr()
    assert "2 accounts created" in captured.out


def test_roth_in_account_name_defaults_to_tax_free(tmp_path: Path):
    positions_md = """\
| Ticker | Account | Shares | AvgCost | Status |
|--------|---------|--------|---------|--------|
| AAA | Spouse Roth IRA | 10 | 33.87 | Active |
| BBB | Roth IRA | 10 | 33.87 | Active |
| CCC | Chase | 10 | 33.87 | Active |
| DDD | ETRADE | 10 | 33.87 | Active |
| EEE | RH | 10 | 33.87 | Active |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", REAL_STYLE_TRANSACTIONS_MD)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    tax_types = {a.name: a.tax_type for a in session.exec(select(Account)).all()}
    assert tax_types["Spouse Roth IRA"] == TaxType.tax_free
    assert tax_types["Roth IRA"] == TaxType.tax_free
    assert tax_types["Chase"] == TaxType.taxable
    assert tax_types["ETRADE"] == TaxType.taxable
    assert tax_types["RH"] == TaxType.taxable


def test_malformed_row_prints_warning_instead_of_vanishing(tmp_path: Path, capsys):
    # The 3rd data row has an extra '|' inside the Status cell, producing one
    # extra cell versus the 5-column header — it must be skipped loudly, not
    # silently dropped.
    positions_md = """\
| Ticker | Account | Shares | AvgCost | Status |
|--------|---------|--------|---------|--------|
| NVDA | Chase | 220.696 | 33.87 | Active |
| BAD | Chase | 10 | 1.00 | Act|ive |
"""
    positions_path = _write(tmp_path, "positions.md", positions_md)
    transactions_path = _write(tmp_path, "transactions.md", REAL_STYLE_TRANSACTIONS_MD)

    session = _new_session()
    migrate(session, user_id="u1", positions_path=positions_path, transactions_path=transactions_path)

    tickers = {lot.ticker for lot in session.exec(select(Lot)).all()}
    assert "BAD" not in tickers
    assert "NVDA" in tickers

    captured = capsys.readouterr()
    assert "WARNING: skipping malformed row" in captured.out


# --- Command line entry ---------------------------------------------------
# The script has had a working migrate() since Task 8 and no way to call it.
# Everything below is about being able to run it, and to survive running it
# wrong: this repo has no delete endpoint anywhere, so a bad import can only
# be undone in the SQL editor.


def test_parser_reads_the_three_required_arguments():
    parser = build_parser()

    args = parser.parse_args(
        [
            "--positions", "/tmp/positions.md",
            "--transactions", "/tmp/transactions.md",
            "--user-id", "sub-123",
        ]
    )

    assert args.positions == Path("/tmp/positions.md")
    assert args.transactions == Path("/tmp/transactions.md")
    assert args.user_id == "sub-123"


def test_parser_rejects_a_call_with_no_arguments():
    """argparse exits rather than silently importing into who-knows-where."""
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args([])


# --- dry run --------------------------------------------------------------


def _both_files(tmp_path: Path) -> tuple[Path, Path]:
    return (
        _write(tmp_path, "positions.md", POSITIONS_MD),
        _write(tmp_path, "transactions.md", TRANSACTIONS_MD),
    )


def _counts(session: Session) -> tuple[int, int, int]:
    return (
        len(session.exec(select(Account)).all()),
        len(session.exec(select(Lot)).all()),
        len(session.exec(select(Trade)).all()),
    )


def test_dry_run_leaves_the_database_exactly_as_it_found_it(tmp_path: Path):
    positions, transactions = _both_files(tmp_path)
    session = _new_session()

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    assert _counts(session) == (0, 0, 0)


def test_dry_run_actually_builds_the_rows_before_discarding_them(tmp_path: Path):
    """Row counts alone do not pin this down.

    A dry run that returns early and adds nothing leaves the same three
    zeroes behind, so the assertion above passes just as happily against an
    implementation that skips the write path entirely — which is precisely
    what must not happen. Skipping would hide unique-constraint and
    foreign-key failures until the real run, i.e. until there is no dry run
    left to catch them.

    So this watches the objects exist in the session before the rollback.
    """
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    seen: list[int] = []

    original_rollback = session.rollback

    def _record_then_rollback():
        seen.append(len(session.new) + len(session.identity_map))
        original_rollback()

    session.rollback = _record_then_rollback  # type: ignore[method-assign]

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    assert seen, "rollback was never called — the dry run did not take the write path"
    assert seen[0] > 0, "nothing was pending at rollback time; the rows were never built"
    assert _counts(session) == (0, 0, 0)


def test_dry_run_and_real_run_report_the_same_numbers(tmp_path: Path, capsys):
    """The two paths diverge only at the final commit/rollback, so their
    summaries have to agree. If they can drift, the dry run stops being
    evidence about the real one."""
    positions, transactions = _both_files(tmp_path)

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)
    dry_output = capsys.readouterr().out

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions)
    real_output = capsys.readouterr().out

    def _numbers(text: str) -> list[str]:
        import re
        return re.findall(r"[\d,]+\.\d+|\b\d+\b", text)

    assert _numbers(dry_output) == _numbers(real_output)


def test_main_threads_its_arguments_into_migrate(tmp_path: Path, monkeypatch):
    """main() is the only thing production ever runs, and nothing was
    watching it. A renamed keyword here would surface as a TypeError in the
    middle of a production import."""
    import migrate_from_markdown as mod

    positions, transactions = _both_files(tmp_path)
    captured: dict = {}

    monkeypatch.setattr(mod, "create_engine", lambda url: None)
    monkeypatch.setattr(mod, "Session", lambda engine: _NullSession())
    monkeypatch.setattr(mod, "migrate", lambda session, **kw: captured.update(kw))
    monkeypatch.setattr(
        mod, "_settings_database_url", lambda: "sqlite://", raising=False
    )

    mod.main(
        [
            "--positions", str(positions),
            "--transactions", str(transactions),
            "--user-id", "sub-abc",
            "--dry-run",
        ]
    )

    assert captured == {
        "user_id": "sub-abc",
        "positions_path": positions,
        "transactions_path": transactions,
        "dry_run": True,
        "force": False,
    }


class _NullSession:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --- non-empty database gate ----------------------------------------------
# The script is not idempotent: _get_or_create_account dedupes accounts, but
# lots and trades are created afresh every run, so a second run doubles the
# data. There is no delete endpoint anywhere in this repo, so cleaning that
# up means the SQL editor.


def _seed_account(session: Session, user_id: str = "u1") -> Account:
    account = Account(user_id=user_id, name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _seed_lot(session: Session, user_id: str = "u1") -> Lot:
    account = _seed_account(session, user_id)
    lot = Lot(user_id=user_id, account_id=account.id, ticker="OLD",
              current_shares=1, avg_cost=1.0, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    return lot


def test_refuses_to_run_when_the_user_already_has_lots(tmp_path: Path):
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_lot(session)

    with pytest.raises(AlreadyImported) as exc_info:
        migrate(session, user_id="u1", positions_path=positions,
                transactions_path=transactions)

    message = str(exc_info.value)
    assert "u1" in message
    assert "--force" in message


def test_accounts_alone_do_not_trip_the_gate(tmp_path: Path):
    """Creating the accounts first over MCP is the bootstrap README
    recommends, so gating on accounts would block the documented path. Only
    a lot proves the import already ran."""
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_account(session)

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions)

    assert session.exec(select(Lot)).all(), "import was blocked by an account alone"


def test_force_overrides_the_gate(tmp_path: Path):
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_lot(session)

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions, force=True)

    assert len(session.exec(select(Lot)).all()) > 1


def test_dry_run_is_not_subject_to_the_gate(tmp_path: Path):
    """Blocking a dry run would be pointless — it writes nothing — and
    looking at the summary again after an import is a reasonable thing to
    want."""
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_lot(session)

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    assert len(session.exec(select(Lot)).all()) == 1


def test_another_users_lots_do_not_trip_the_gate(tmp_path: Path):
    """The gate is per user_id on purpose: local and production run under
    different ones."""
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_lot(session, user_id="somebody-else")

    migrate(session, user_id="u1", positions_path=positions,
            transactions_path=transactions)

    assert session.exec(select(Lot).where(Lot.user_id == "u1")).all()


# --- reconciliation output ------------------------------------------------
# positions.md states no total to diff against, so checking the import means
# reading the per-lot lines against the Active + ETF tables by eye. The
# output has to be organised for that. tax_type is in there because it
# cannot be changed after creation and there is no delete endpoint — a wrong
# one means SQL surgery, so it has to be visible before the write.


def test_summary_names_each_account_with_its_tax_type(tmp_path: Path, capsys):
    positions, transactions = _both_files(tmp_path)

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    out = capsys.readouterr().out
    assert "Chase" in out
    assert "taxable" in out


def test_summary_gives_each_lot_its_own_line_with_status(tmp_path: Path, capsys):
    positions, transactions = _both_files(tmp_path)

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    lot_lines = [
        line for line in capsys.readouterr().out.splitlines()
        if "NVDA" in line and "shares=" in line
    ]
    assert len(lot_lines) == 1
    line = lot_lines[0]
    assert "Chase" in line
    assert "avg_cost=" in line
    assert "status=" in line


def test_summary_counts_the_opening_balance_rows_it_absorbed(tmp_path: Path, capsys):
    """Those rows become opening_* fields rather than trades. Without a
    count, a reader comparing trade totals against transactions.md finds a
    shortfall and no explanation for it."""
    positions, transactions = _both_files(tmp_path)

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    out = capsys.readouterr().out
    assert "opening balance" in out.lower()
    assert "1 " in out  # the fixture has exactly one Jan1开盘余额 row


def test_summary_reports_zero_skipped_rows_explicitly(tmp_path: Path, capsys):
    """Printed only when non-zero, "none were skipped" and "this script does
    not report skips" look identical."""
    positions, transactions = _both_files(tmp_path)

    migrate(_new_session(), user_id="u1", positions_path=positions,
            transactions_path=transactions, dry_run=True)

    assert "zero-share" in capsys.readouterr().out


def test_main_reports_the_gate_instead_of_a_traceback(tmp_path: Path, monkeypatch, capsys):
    """The gate is an expected outcome. A traceback would bury the one line
    telling the operator what to do about it."""
    import migrate_from_markdown as mod

    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    _seed_lot(session)

    monkeypatch.setattr(mod, "create_engine", lambda url: None)
    monkeypatch.setattr(mod, "Session", lambda engine: _Passthrough(session))
    monkeypatch.setattr(mod, "_settings_database_url", lambda: "sqlite://")

    code = mod.main(
        ["--positions", str(positions), "--transactions", str(transactions),
         "--user-id", "u1"]
    )

    assert code == 1
    out = capsys.readouterr().out
    assert "refusing to import" in out
    assert "--force" in out


class _Passthrough:
    def __init__(self, session):
        self._session = session

    def __enter__(self):
        return self._session

    def __exit__(self, *exc):
        return False


def test_summary_is_printed_before_the_write_lands(tmp_path: Path, capsys):
    """The tax_type lines exist to be checked before anything immutable is
    written. Printed after the commit they are a receipt, not a check.

    Every other reconciliation test runs with dry_run=True, where the
    rollback makes "printed before the write" and "printed after it" look
    identical — so none of them can see this. Ordering has to be watched on
    a real run.
    """
    positions, transactions = _both_files(tmp_path)
    session = _new_session()
    order: list[str] = []

    original_commit = session.commit

    def _record_commit():
        order.append("commit")
        original_commit()

    session.commit = _record_commit  # type: ignore[method-assign]

    class _Tee:
        def write(self, text):
            if "tax_type=" in text:
                order.append("print")
            return len(text)

        def flush(self):
            pass

    import contextlib

    with contextlib.redirect_stdout(_Tee()):
        migrate(session, user_id="u1", positions_path=positions,
                transactions_path=transactions)

    assert "print" in order, "the tax_type lines were never printed"
    assert "commit" in order, "nothing was committed"
    assert order.index("print") < order.index("commit"), (
        f"summary printed after the write landed: {order}"
    )


# --- source table selection, against the real files -----------------------
# These lock in two behaviours that already work and that both look like
# omissions. Written only in a commit message, someone would helpfully
# "fix" them: importing the Closed Positions table, and deriving
# opening_date from the Active table's Entry Date column.

_REPO = Path(__file__).resolve().parents[2]
REAL_DATA = _REPO.parent / "personal" / "rwh-overlay" / "data"

real_data = pytest.mark.skipif(
    not (REAL_DATA / "positions.md").exists(),
    reason="rwh-overlay checkout not present",
)


@real_data
def test_closed_table_accounts_never_reach_the_database():
    """`Both Roth` is not an account — its own note in positions.md reads
    "Spouse Roth IRA 70股 + Roth IRA 100股", and transactions.md splits it
    correctly. `Sp Roth` is shorthand for `Spouse Roth IRA`. Both appear
    ONLY in the Closed Positions table, so excluding that table is also
    what keeps these two out of the accounts table."""
    session = _new_session()

    migrate(session, user_id="u1",
            positions_path=REAL_DATA / "positions.md",
            transactions_path=REAL_DATA / "transactions.md")

    names = {a.name for a in session.exec(select(Account)).all()}
    assert "Both Roth" not in names
    assert "Sp Roth" not in names
    assert names, "no accounts were built at all — the fixture is not exercising anything"


@real_data
def test_only_the_five_real_accounts_are_created():
    session = _new_session()

    migrate(session, user_id="u1",
            positions_path=REAL_DATA / "positions.md",
            transactions_path=REAL_DATA / "transactions.md")

    # Not spelled out: the account names live in the data file, which is not
    # in this repository. What is being pinned is the COUNT -- every row in
    # positions.md maps onto one of five accounts, and the two multi-account
    # labels above become none of their own.
    names = {a.name for a in session.exec(select(Account)).all()}
    assert len(names) == 5


@real_data
def test_opening_balance_rows_become_fields_not_trades():
    """They are dated 2026-01-01 with action=buy, and their own note says
    "非真实交易". They are the day0 baseline, not executions."""
    session = _new_session()

    migrate(session, user_id="u1",
            positions_path=REAL_DATA / "positions.md",
            transactions_path=REAL_DATA / "transactions.md")

    lots = session.exec(select(Lot)).all()
    with_opening = [l for l in lots if l.opening_shares]
    assert len(with_opening) == 12
    for lot in with_opening:
        assert lot.opening_date is not None
        assert lot.opening_cost_per_share is not None


@real_data
def test_entry_date_is_not_used_as_opening_date():
    """opening_* means "where this stood at day0"; Entry Date means "when
    the position was first opened". Different questions. Lots without a
    Jan1开盘余额 row keep a null opening_date even though positions.md
    knows their entry date."""
    session = _new_session()

    migrate(session, user_id="u1",
            positions_path=REAL_DATA / "positions.md",
            transactions_path=REAL_DATA / "transactions.md")

    lots = session.exec(select(Lot)).all()
    without_opening = [l for l in lots if not l.opening_shares]
    assert without_opening, "every lot had an opening balance — this asserts nothing"
    assert all(l.opening_date is None for l in without_opening)


def test_the_documented_invocation_actually_runs(tmp_path: Path):
    """Run the script the way the contract says to run it.

    Every other test imports migrate_from_markdown through conftest, which
    puts backend/ and scripts/ on sys.path first. That is not how an
    operator invokes it, and it hid a ModuleNotFoundError: run directly,
    sys.path[0] is scripts/, so `import app.models` finds nothing. The
    documented command failed on the first real attempt while all 28 tests
    were green.
    """
    import subprocess
    import sys

    positions, transactions = _both_files(tmp_path)
    script = _REPO / "scripts" / "migrate_from_markdown.py"

    result = subprocess.run(
        [sys.executable, str(script), "--positions", str(positions),
         "--transactions", str(transactions), "--user-id", "u1", "--dry-run"],
        cwd=_REPO / "backend",
        capture_output=True,
        text=True,
    )

    assert "ModuleNotFoundError" not in result.stderr, result.stderr
    assert "No module named" not in result.stderr, result.stderr


def test_imported_levels_are_marked_unknown_not_planned(tmp_path: Path):
    """The markdown says what the level is, never whether it is placed.

    Recording that as `planned` would assert something the file never
    said, and the positions page renders the assertion as fact.
    """
    # Its own fixture: one row WITH levels and one WITHOUT, so the test
    # distinguishes "marked unknown" from "marked at all".
    md = """| Ticker | Account | Shares | AvgCost | Stop | Target 1 | Target 2 | Status |
|--------|---------|--------|---------|------|----------|----------|--------|
| WOLF | Roth IRA | 20 | 29.90 | $51.00 | $60.00 | $70.00 | Active |
| NVDA | Chase | 220.696 | 33.87 |  |  |  | Active |
"""
    positions_path = tmp_path / "positions.md"
    positions_path.write_text(md, encoding="utf-8")
    transactions_path = tmp_path / "transactions.md"
    transactions_path.write_text(TRANSACTIONS_MD, encoding="utf-8")

    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    migrate(
        session, user_id="u1",
        positions_path=positions_path, transactions_path=transactions_path,
    )

    wolf = session.exec(select(Lot).where(Lot.ticker == "WOLF")).one()

    assert wolf.stop == 51.0
    assert wolf.stop_order == "unknown"
    assert wolf.target1_order == "unknown"
    assert wolf.target2_order == "unknown"

    nvda = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert nvda.stop is None and nvda.stop_order is None

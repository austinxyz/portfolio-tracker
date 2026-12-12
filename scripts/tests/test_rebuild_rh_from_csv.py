"""Rebuilding a Robinhood lot from the broker's activity CSV.

The nine checks this script makes were each proved by a one-off probe
during the run that wrote them, and a probe proves nothing twice. These
are the repeatable form.

Two of them are here because the first version of the script got them
WRONG in a way that produced perfect-looking output:

  * `--opening` was solved from `--expected-shares` rather than read from
    the January statement. Every check downstream then became incapable
    of failing -- a wrong expected total, or a CSV missing thirty trades,
    was absorbed into the opening balance and the run still reported
    every dividend anchor at +0.000000.

  * the price was taken from the `Price` column, which is a rounded
    average of an order's fills. On the real file it is wrong in both
    directions: MAGC 100 shares at 21.16 settled for 2116.30, AREC 200 at
    2.24 for 446.96. `Amount` is the cash that moved.

HEADERS is copied verbatim from a real export. The rows are built in the
real causal direction -- Amount is given, the Price column is derived
from it and rounded -- because a fixture that computes Amount from an
exact price makes the two columns agree by construction, and then no test
can tell a reader that takes the right one from a reader that takes the
display one. This repo has already shipped a parser against an invented
header once.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import (
    Account, AnnualBaseline, Lot, LotStatus, TaxType, Trade, TradeAction,
)

import rebuild_rh_from_csv as mod
from rebuild_rh_from_csv import CsvUnusable, RebuildRejected, rebuild

USER = "user-under-test"
JAN1 = date(2026, 1, 1)

HEADERS = [
    "Activity Date", "Process Date", "Settle Date", "Instrument",
    "Description", "Trans Code", "Quantity", "Price", "Amount",
]


def _row(when, ticker, code, quantity, amount, description=None):
    """One activity line, filled the way the export fills it.

    `Price` is derived from Amount and rounded, never the other way round:
    that is the direction the real file is written in, and reversing it
    would hide which column a reader took.
    """
    qty = Decimal(str(quantity))
    gross = Decimal(str(amount)).copy_abs()
    shown = (gross / qty).quantize(Decimal("0.01")) if qty else Decimal(0)
    cash = f"({gross:.2f})" if code == "Buy" else f"{gross:.2f}"
    return [
        when, when, when, ticker,
        # The real cell is three lines: name, CUSIP, and "Recurring".
        description or f"{ticker} Inc\nCUSIP: 000000000\nRecurring",
        code, str(quantity), f"${shown}", f"${cash}".replace("$(", "($"),
    ]


def _dividend(when, ticker, record, shares, amount):
    """A CDIV line. The share count it names is the broker stating a
    holding, as of the RECORD date buried in the description -- not the
    payment date in the Activity Date column."""
    return [
        when, when, when, ticker,
        f"Cash Div: R/D {record} P/D {when} - {shares} shares at 0.5",
        "CDIV", "", "", f"${amount}",
    ]


def _write(tmp_path, rows, name="activity.csv"):
    import csv

    path = tmp_path / name
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return str(path)


# Two buys and a sale, ending at 60 shares from an opening of 50.
BASE_ROWS = [
    _row("3/2/2026", "ZZ", "Buy", "40", "4000.00"),
    _row("4/6/2026", "ZZ", "Sell", "30", "3300.00"),
]


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def account(session):
    a = Account(user_id=USER, name="RH", tax_type=TaxType.taxable)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker="ZZ", **kw):
    kw.setdefault("current_shares", 0.0)
    kw.setdefault("status", LotStatus.active)
    if kw.get("avg_cost") is not None:
        kw.setdefault("avg_cost_source", "recorded")
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker, **kw)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _run(session, paths, *, opening, expected, tickers=("ZZ",), write=True):
    trades, anchors = mod.read_csv_activity(paths, tickers)
    return rebuild(
        session,
        user_id=USER,
        csv_trades=trades,
        anchors=anchors,
        openings={k: Decimal(str(v)) for k, v in opening.items()},
        expected_shares={k: Decimal(str(v)) for k, v in expected.items()},
        tickers=tickers,
        write=write,
    )


# --- the price column is not the price ---------------------------------


class TestThePriceComesFromTheAmount:
    def test_the_rounded_price_column_is_not_what_is_written(self, tmp_path):
        # 446.96 over 200 is 2.2348, which the export displays as 2.23.
        # Reading the column loses 1.04 on the sale -- and the error runs
        # the other way just as often, so a total cannot reveal it.
        path = _write(tmp_path, [_row("4/14/2026", "ZZ", "Sell", "200", "446.96")])
        trades, _ = mod.read_csv_activity([path], ("ZZ",))

        assert trades[0].price == Decimal("2.2348000")
        assert trades[0].shares * trades[0].price == Decimal("446.9600000")

    def test_a_price_column_that_cannot_be_a_rounded_average_is_refused(
        self, tmp_path
    ):
        # Not a tolerance for sloppiness: more than a percent apart means
        # the file is not the shape this reads, and guessing which column
        # is right would be inventing a trade.
        rows = [_row("3/2/2026", "ZZ", "Buy", "40", "4000.00")]
        rows[0][7] = "$10000.00"
        path = _write(tmp_path, rows)

        with pytest.raises(CsvUnusable, match="Price column"):
            mod.read_csv_activity([path], ("ZZ",))

    def test_a_debit_in_parentheses_is_read_as_a_purchase(self, tmp_path):
        # ($250.00) is how every buy writes its Amount. Decimal() on the
        # raw cell raises InvalidOperation, which reads like a broken file.
        path = _write(tmp_path, [_row("3/2/2026", "ZZ", "Buy", "40", "4000.00")])
        trades, _ = mod.read_csv_activity([path], ("ZZ",))

        assert trades[0].action == "buy"
        assert trades[0].price == Decimal("100.0000000")


# --- one order, several fills ------------------------------------------


class TestSameDayFills:
    def test_two_fills_of_one_order_both_survive(self, tmp_path):
        # VTI really did buy 0.305325 and 70 shares on 2026-04-17 at the
        # same price. Keyed by (ticker, date, action) one of them vanishes
        # silently, and the holding comes out 70 shares short.
        path = _write(tmp_path, [
            _row("4/17/2026", "ZZ", "Buy", "0.305325", "106.40"),
            _row("4/17/2026", "ZZ", "Buy", "70", "24393.60"),
        ])

        trades, _ = mod.read_csv_activity([path], ("ZZ",))

        assert sorted(t.shares for t in trades) == [
            Decimal("0.305325"), Decimal("70"),
        ]

    def test_the_same_day_in_two_exports_is_not_counted_twice(self, tmp_path):
        # A one-month export inside a year-to-date one overlaps. Both list
        # the same two fills, and the rebuild must see two, not four.
        rows = [
            _row("4/17/2026", "ZZ", "Buy", "0.305325", "106.40"),
            _row("4/17/2026", "ZZ", "Buy", "70", "24393.60"),
        ]
        a = _write(tmp_path, rows, "ytd.csv")
        b = _write(tmp_path, rows, "april.csv")

        trades, _ = mod.read_csv_activity([a, b], ("ZZ",))

        assert len(trades) == 2

    def test_two_exports_that_disagree_are_refused(self, tmp_path):
        a = _write(tmp_path, [_row("3/2/2026", "ZZ", "Buy", "40", "4000.00")], "a.csv")
        b = _write(tmp_path, [_row("3/2/2026", "ZZ", "Buy", "41", "4000.00")], "b.csv")

        with pytest.raises(CsvUnusable, match="disagree"):
            mod.read_csv_activity([a, b], ("ZZ",))


# --- the assertions have to be able to fail ----------------------------


class TestTheEndStateIsChecked:
    """--opening and --expected-shares come from two different statements.

    The first version derived the opening from the expected total, so the
    end state equalled the target by construction and nothing below could
    refuse anything. These are the tests that would have caught it.
    """

    def test_a_wrong_expected_total_is_refused(self, session, account, tmp_path):
        _lot(session, account, current_shares=60.0, avg_cost=100.0,
             opening_shares=50.0, opening_cost_per_share=90.0)
        path = _write(tmp_path, BASE_ROWS)

        with pytest.raises(RebuildRejected, match="expected-shares"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 61})

    def test_a_csv_missing_a_trade_is_refused(self, session, account, tmp_path):
        _lot(session, account, current_shares=60.0, avg_cost=100.0,
             opening_shares=50.0, opening_cost_per_share=90.0)
        # The sale alone. A script that solved the opening from the target
        # would report this as a clean run.
        path = _write(tmp_path, [BASE_ROWS[1]])

        with pytest.raises(RebuildRejected, match="expected-shares"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

    def test_the_right_figures_are_accepted(self, session, account, tmp_path):
        lot = _lot(session, account, current_shares=0.0, avg_cost=100.0,
                   opening_shares=50.0, opening_cost_per_share=90.0)
        path = _write(tmp_path, BASE_ROWS)

        _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

        session.refresh(lot)
        assert lot.current_shares == pytest.approx(60.0)
        assert lot.status == LotStatus.active


class TestTheBrokersOwnShareCounts:
    def test_a_dividend_record_date_that_disagrees_is_refused(
        self, session, account, tmp_path
    ):
        _lot(session, account, current_shares=60.0, avg_cost=100.0,
             opening_shares=50.0, opening_cost_per_share=90.0)
        # 50 + 40 bought on 3/2 is 90 on the record date, not 95.
        path = _write(tmp_path, BASE_ROWS + [
            _dividend("3/31/2026", "ZZ", "2026-03-20", "95", "47.50"),
        ])

        with pytest.raises(RebuildRejected, match="dividend"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

    def test_the_record_date_is_used_not_the_payment_date(
        self, session, account, tmp_path
    ):
        # Paid 4/30, for a holding as of 3/20 -- before the 4/6 sale. Read
        # off the Activity Date the replay is 60 shares and this refuses,
        # and the refusal would look like a real disagreement.
        _lot(session, account, current_shares=60.0, avg_cost=100.0,
             opening_shares=50.0, opening_cost_per_share=90.0)
        path = _write(tmp_path, BASE_ROWS + [
            _dividend("4/30/2026", "ZZ", "2026-03-20", "90", "45.00"),
        ])

        plan = _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

        assert [(a[1], a[4]) for a in plan.anchors] == [
            (date(2026, 3, 20), Decimal(0))
        ]


# --- what must not be destroyed ----------------------------------------


class TestRowsTheCsvCannotReplace:
    @pytest.mark.parametrize("field,value", [
        ("cost_basis_per_share", 34.9),
        ("kind", "rsu_vest"),
        ("fees", 0.07),
    ])
    def test_a_row_carrying_more_than_the_csv_holds_is_refused(
        self, session, account, tmp_path, field, value
    ):
        # KWEB's sale carries an imported cost basis and a fee. Deleting
        # and reinserting it from a file with neither column destroys the
        # only copy, and the row would look perfectly ordinary afterwards.
        lot = _lot(session, account, current_shares=60.0, avg_cost=100.0,
                   opening_shares=50.0, opening_cost_per_share=90.0)
        extra = {field: value}
        if field == "cost_basis_per_share":
            extra["cost_basis_source"] = "imported"
        session.add(Trade(lot_id=lot.id, action=TradeAction.buy, shares=40.0,
                          price=100.0, trade_date=date(2026, 3, 2), **extra))
        session.commit()
        path = _write(tmp_path, BASE_ROWS)

        with pytest.raises(RebuildRejected, match="cannot replace"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

    def test_trades_after_the_window_are_left_alone(
        self, session, account, tmp_path
    ):
        lot = _lot(session, account, current_shares=70.0, avg_cost=100.0,
                   opening_shares=50.0, opening_cost_per_share=90.0)
        session.add(Trade(lot_id=lot.id, action=TradeAction.buy, shares=10.0,
                          price=120.0, trade_date=date(2026, 9, 1)))
        session.commit()
        path = _write(tmp_path, BASE_ROWS)

        _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 70})

        kept = session.exec(
            select(Trade).where(Trade.trade_date == date(2026, 9, 1))
        ).all()
        assert len(kept) == 1
        session.refresh(lot)
        assert lot.current_shares == pytest.approx(70.0)


class TestABrokerCheckedBasisIsNotOverwritten:
    def test_a_sheet_basis_survives_and_keeps_its_check_date(
        self, session, account, tmp_path
    ):
        # `lots_avg_cost_as_of_only_when_checked` ties the date to the
        # source, so re-sourcing to 'recorded' would force the date to
        # NULL -- throwing away the fact that a human checked this figure
        # against the broker's own sheet.
        # Carried in at the same 100 the window buys at, so the trades
        # work out to exactly the stored figure. Deliberate here: this
        # case is about the source and the date surviving, and a fixture
        # that also disagreed on the value could not show which of the two
        # things made it refuse. The disagreement has its own case below.
        lot = _lot(session, account, current_shares=0.0, avg_cost=100.0,
                   avg_cost_source="broker_sheet", avg_cost_as_of=date(2026, 8, 17),
                   opening_shares=50.0, opening_cost_per_share=100.0)
        path = _write(tmp_path, BASE_ROWS)

        _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

        session.refresh(lot)
        assert lot.avg_cost == pytest.approx(100.0)
        assert lot.avg_cost_source == "broker_sheet"
        assert lot.avg_cost_as_of == date(2026, 8, 17)

    def test_a_sheet_basis_the_trades_contradict_is_refused(
        self, session, account, tmp_path
    ):
        _lot(session, account, current_shares=0.0, avg_cost=42.0,
             avg_cost_source="broker_sheet", avg_cost_as_of=date(2026, 8, 17),
             opening_shares=50.0, opening_cost_per_share=90.0)
        path = _write(tmp_path, BASE_ROWS)

        with pytest.raises(RebuildRejected, match="broker_sheet"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})


# --- the year-start fact -----------------------------------------------


class TestTheYearStartBaseline:
    def test_a_lot_opened_inside_the_year_loses_its_baseline(
        self, session, account, tmp_path
    ):
        # seed_annual_baselines derives the count from current_shares when
        # no trades exist, so three lots bought mid-year were each handed a
        # January 1 position they never had. Setting it
        # to zero is not available (`annual_baselines_shares_positive`),
        # and would be the wrong claim anyway: a baseline IS the statement
        # that shares were carried in.
        lot = _lot(session, account, current_shares=40.0, avg_cost=100.0)
        session.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                                   shares=40.0, price_per_share=214.21,
                                   source="derived_close"))
        session.commit()
        path = _write(tmp_path, [BASE_ROWS[0]])

        _run(session, [path], opening={"ZZ": 0}, expected={"ZZ": 40})

        assert session.exec(select(AnnualBaseline)).all() == []

    def test_a_baseline_that_understates_the_opening_is_corrected(
        self, session, account, tmp_path
    ):
        # POET's said 100 where the January statement says 200.
        lot = _lot(session, account, current_shares=60.0, avg_cost=100.0,
                   opening_shares=50.0, opening_cost_per_share=90.0)
        session.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                                   shares=25.0, price_per_share=90.0,
                                   source="derived_close"))
        session.commit()
        path = _write(tmp_path, BASE_ROWS)

        _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

        assert session.exec(select(AnnualBaseline)).one().shares == pytest.approx(50.0)

    def test_half_an_opening_pair_is_never_written(
        self, session, account, tmp_path
    ):
        # opening_shares and opening_cost_per_share are written together
        # from the rows noted Jan1开盘余额. seed_annual_baselines branches
        # on `opening_shares > 0` and then DEMANDS the price, raising and
        # refusing its WHOLE run -- so filling in a share count for a lot
        # with no year-start price blocks the step that would have
        # supplied the baseline.
        lot = _lot(session, account, current_shares=0.0, avg_cost=100.0,
                   avg_cost_source="broker_sheet", avg_cost_as_of=date(2026, 8, 17))
        path = _write(tmp_path, BASE_ROWS)

        _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 60})

        session.refresh(lot)
        assert not lot.opening_shares
        assert lot.opening_cost_per_share is None


class TestALotTheLedgerHasNeverHad:
    def test_a_missing_lot_is_created_and_closed_when_the_year_ends_at_zero(
        self, session, account, tmp_path
    ):
        # Seven of these were simply absent on the first real run: sales in
        # a taxable account that no realised figure had ever seen.
        path = _write(tmp_path, [_row("4/14/2026", "ZZ", "Sell", "200", "446.96")])

        plan = _run(session, [path], opening={"ZZ": 200}, expected={"ZZ": 0})

        lot = session.exec(select(Lot).where(Lot.ticker == "ZZ")).one()
        assert lot.status == LotStatus.closed
        assert lot.current_shares == pytest.approx(0.0)
        assert plan.created == [("ZZ", "closed")]
        assert session.exec(select(Trade)).one().shares == pytest.approx(200.0)

    def test_a_lot_still_holding_shares_with_nothing_to_value_them_at_refuses(
        self, session, account, tmp_path
    ):
        # Carried-in shares need a year-start mark or a broker-checked
        # basis. Valuing them at zero reports the position's whole history
        # as this year's gain.
        path = _write(tmp_path, [_row("3/2/2026", "ZZ", "Buy", "40", "4000.00")])

        with pytest.raises(RebuildRejected, match="nothing to value"):
            _run(session, [path], opening={"ZZ": 50}, expected={"ZZ": 90})

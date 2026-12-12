"""One contract, one reader per broker.

Three brokers' realised gain-and-loss exports disagree about more than
layout, and the shape of this package follows from that:

    E*TRADE   xlsx, 47 columns, tax-lot rows, NO term columns
              (has Date Acquired)
    Chase     csv, 36 columns, tax-lot rows, term split present and CORRECT
              (thirteen lots checked against the dates, all agreed)
    Fidelity  csv, 9 columns, tax-lot rows, term split present and WRONG
              (all 65 lots reported long, 59 of them held under a year,
              including a six-day hold — a Roth is not classified for tax,
              so the broker simply does not fill it in)

The only things all three carry are ticker, quantity, acquired date, sold
date, cost and proceeds. Everything else stays inside its own reader, so
adding a fourth broker means adding a module rather than reading three.

Term is derived HERE, once, from the dates. A broker's own term columns are
only ever a reconciliation assertion — copying Fidelity's would misreport
fifty-nine disposals as long-term.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Literal, Sequence

Term = Literal["short", "long"]


class BrokerGLUnusable(Exception):
    """The export cannot be used, so nothing at all will be written.

    Not a warning. Every raise site has a "carry on with fewer rows"
    alternative that would look like success in the output.
    """


def _one_year_after(day: date) -> date:
    """The anniversary. February 29 lands on March 1.

    THAT IS A CHOICE, NOT A FACT. February 29 has no anniversary in a common
    year, and February 28 is equally defensible. March 1 is taken because
    "more than one year" reads as having crossed the whole of February. No
    real lot in any of the three exports exercises this branch, so the only
    thing recording the decision is the test beside it.
    """
    try:
        return day.replace(year=day.year + 1)
    except ValueError:
        return date(day.year + 1, 3, 1)


def classify_term(acquired: date, sold: date) -> Term:
    """Long only when the sale is PAST the one-year anniversary.

    Not "days > 365". That rule inverts across a leap year: acquired
    2024-01-01 and sold 2025-01-01 spans 366 days and is short-term,
    because a full year has been reached and not exceeded.

    None of the three real exports can tell the two rules apart — Chase's
    nearest boundary is 295 days — so this is held by a constructed case
    and nothing else.
    """
    return "long" if sold > _one_year_after(acquired) else "short"


_MONEY = re.compile(r"[,$\s]")


def _parse_money(raw: Any) -> float:
    """A broker's money cell as a number, or a refusal.

    Handles the sign appearing before OR after the currency symbol -- both
    occur in these files (`-$132.00`, `+$3`).
    """
    # The wording matters. Whoever reads this is looking at a refused row in
    # an import report and deciding whether the export is wrong or the
    # account genuinely has no basis for those shares -- and the reason a
    # blank cannot simply be taken as zero is the thing to say out loud.
    _BLANK = (
        "cost is blank, and a blank cannot be read as 0.00: a zero basis "
        "reports the entire proceeds as gain and looks entirely ordinary"
    )
    if raw is None:
        raise ValueError(f"cost is missing -- {_BLANK}")
    if isinstance(raw, (int, float)):
        return float(raw)

    text = _MONEY.sub("", str(raw))
    if not text or text in ("--", "-"):
        raise ValueError(_BLANK)
    negative = text.startswith("-")
    text = text.lstrip("+-")
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"cost is not a number: {raw!r}") from exc
    return -value if negative else value


def expand(path: "str | Path") -> Path:
    """A path with `~` resolved to the home directory.

    Every reader goes through this. The owner runs these scripts from
    PowerShell, which -- unlike bash -- does NOT expand `~` when handing an
    argument to a native executable, so Python receives the tilde literally.

    The failure this prevents is the quiet kind. Without expansion the
    reader's own guard fires and says "gain & loss export not found at
    ~\\Downloads\\realizedGainOrLoss.csv" -- a missing-file message naming a
    file that is exactly where it says it is. Nothing in it suggests the
    shell, and the runbook writes `~` throughout.
    """
    return Path(path).expanduser()


def read_csv_rows(path: "str | Path", *, required: Sequence[str]) -> list[dict]:
    """A broker csv as dicts, or a refusal naming the columns that are gone.

    Shared because of the BOM, not to save six lines. Both csv exports are
    written UTF-8-with-BOM, and read as plain utf-8 the first header comes
    back as "﻿Account Name" -- so the required-column check fails, and
    it fails complaining about a column that is plainly there in any editor.
    One copy of that means one place for it to be right.

    Nothing broker-specific happens here: which columns are required is the
    caller's business, and this only reports the ones it was handed.
    """
    import csv

    p = expand(path)
    if not p.is_file():
        raise BrokerGLUnusable(
            f"gain & loss export not found at {p}; this path cannot correct any "
            "cost basis without it, and will not write a partial result"
        )
    with p.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        missing = [c for c in required if c not in headers]
        if missing:
            raise BrokerGLUnusable(
                f"{p} is missing expected columns {missing}. Found: {headers[:12]}..."
            )
        return [dict(row) for row in reader]


@dataclass(frozen=True)
class GainLossRow:
    """One disposed tax lot, in the only shape the downstream knows."""

    ticker: str
    quantity: float
    acquired_date: date
    sell_date: date
    cost_per_share: float
    term: Term
    # E*TRADE only. Kept because which plan a lot came from decides which
    # column its cost is read from, and a reconciliation that cannot say
    # "this was an ESPP row" cannot explain a discrepancy.
    plan_type: str = ""
    # What the broker's own export said the term was, where it said anything
    # at all. RECORDED, NEVER CONSULTED: `term` above is computed from the
    # dates in build(), so there is no code path where this can win. It is
    # here so `term_mismatches` can say the two disagreed -- Fidelity's
    # export disagrees fifty-nine times out of sixty-five.
    broker_term: Term | None = None
    # What the lot sold for, in the broker's terms, as a whole-lot figure.
    #
    # Carried but NEVER WRITTEN to the database: this importer sets a cost
    # basis and nothing else, and the ledger has its own price, share count
    # and fees. It exists so a run can be checked against the realised total
    # printed on the statement -- the one number the owner has in hand, and
    # the one the runbook tells them to copy.
    #
    # None when the export does not give it. `total_realized` then refuses
    # rather than treating it as zero, which would silently understate the
    # total by a whole lot's proceeds.
    proceeds: float | None = None

    @classmethod
    def build(
        cls,
        *,
        ticker: str,
        quantity: Any,
        acquired_date: date,
        sell_date: date,
        cost_per_share: Any,
        plan_type: str = "",
        broker_term: Term | None = None,
        proceeds: Any = None,
    ) -> "GainLossRow":
        """The single construction point, and therefore the single guard.

        THE COST GUARD LIVES HERE, not in the three readers. This repository
        has already been bitten by the other arrangement: when the same rule
        is written twice, the guard grows on one copy and the second one
        silently disagrees.

        A literal zero is refused exactly like a blank. `broker_gl.py` warns
        that a blank "reads as 0.00, which is a usable-looking basis that
        reports the entire proceeds as gain" -- and then checks only for
        blanks, while nine rows of Fidelity's export are a written `$0.00`
        that walks straight past it.

        WHAT A REFUSAL COSTS IS THE CALLER'S DECISION, not this method's,
        and the three readers decide differently on purpose. Fidelity catches
        it per row and counts it, because nine bad rows out of sixty-five are
        an ordinary feature of that account and discarding all sixty-five
        would keep fifty-six good ones out. Chase and E*TRADE let it end the
        file: those exports are small, every row is a disposal whose basis
        the broker knows, and a blank in one of them means the export is
        wrong. What none of them may do is drop a row silently -- that leaves
        the import's count right about what it did and wrong about what the
        file held.
        """
        # A nameless row, refused here for the same reason the cost is: two
        # of the three readers used to skip it quietly, and a quietly skipped
        # row makes the import's count correct about what it did and wrong
        # about what the file held. Nothing downstream can match a lot it
        # was never told about.
        if not str(ticker).strip():
            raise ValueError(
                f"a row sold {sell_date} has no ticker; it cannot be matched to "
                "any lot, and dropping it silently would leave the count looking "
                "complete"
            )
        cost = _parse_money(cost_per_share)
        # isfinite FIRST, and it is not decoration: `float("nan") <= 0` is
        # False, so a cell reading `nan` walks past a plain positivity check
        # and freezes into the row. It then propagates through every sum that
        # touches it, and what surfaces is a NaN total with nothing pointing
        # at the row that caused it. This repository has the same lesson
        # written down already, about a different column.
        if not math.isfinite(cost) or cost <= 0:
            raise ValueError(
                f"{ticker} acquired {acquired_date} sold {sell_date} has a cost "
                f"basis of {cost}; zero, negative or non-finite is not a cost, "
                "and a zero here reports the entire proceeds as gain while "
                "looking ordinary"
            )
        shares = float(quantity)
        if not math.isfinite(shares) or shares <= 0:
            raise ValueError(f"{ticker} sold {sell_date} has quantity {shares}")
        if sell_date < acquired_date:
            raise ValueError(
                f"{ticker} sold {sell_date} before it was acquired {acquired_date}"
            )
        return cls(
            ticker=ticker.strip().upper(),
            quantity=shares,
            acquired_date=acquired_date,
            sell_date=sell_date,
            cost_per_share=cost,
            term=classify_term(acquired_date, sell_date),
            plan_type=plan_type.strip(),
            broker_term=broker_term,
            # Not routed through the cost guard: zero proceeds is a real and
            # ordinary outcome (a worthless position closed out), where a
            # zero COST is the failure this module exists to refuse.
            proceeds=None if proceeds is None or proceeds == "" else float(
                str(proceeds).replace(",", "").replace("$", "").strip()
            ),
        )


def total_realized(rows: Sequence[GainLossRow]) -> float:
    """Proceeds minus cost across every row, in the BROKER'S terms.

    This is what the statement prints and what `--expected-total` is
    compared against. It is deliberately not this ledger's realised figure:
    that one uses this ledger's price, share count and fees, and on DIS the
    share counts do not even agree.

    Refuses outright if any row lacks proceeds. Treating a missing figure as
    zero would understate the total by that lot's whole proceeds, and the
    resulting mismatch would be blamed on the cost column -- sending whoever
    reads it to look in exactly the wrong place.
    """
    missing = [r for r in rows if r.proceeds is None]
    if missing:
        raise BrokerGLUnusable(
            f"{len(missing)} row(s) carry no proceeds, so a realised total "
            f"cannot be computed (first: {missing[0].ticker} sold "
            f"{missing[0].sell_date}). Passing them as zero would understate "
            "the total by their whole proceeds and look like a cost error."
        )
    return sum(r.proceeds - r.cost_per_share * r.quantity for r in rows)


def term_from_realised(short: Any, long: Any) -> Term | None:
    """Which term column a broker put its figure in, if it picked one.

    Two of the three exports split the realised amount across a short column
    and a long one, and the rule for reading that split is the same rule in
    both files even though the column NAMES differ. It lives here rather than
    once per reader: this repository has already shipped one rule twice and
    found the two copies answering differently for the same input.

    None when both are zero or unreadable. A lot that realised nothing is the
    broker declining to classify it, not the broker saying "short", and
    reading it as a claim would put a disagreement note on every break-even
    lot -- burying the real ones, which is how Fidelity's fifty-nine would
    get lost.

    Cost never comes through here. That goes through `_parse_money`, which
    refuses rather than defaulting, because a cost defaulting to zero is the
    exact failure this module exists to stop.
    """
    def _amount(raw: Any) -> float:
        text = str(raw or "").replace(",", "").replace("$", "").strip()
        try:
            return float(text)
        except ValueError:
            return 0.0  # ` --`, blanks, and anything else unreadable

    short_amount, long_amount = _amount(short), _amount(long)
    if short_amount and not long_amount:
        return "short"
    if long_amount and not short_amount:
        return "long"
    return None


def term_mismatches(rows: Sequence[GainLossRow]) -> list[str]:
    """Every lot where the broker's own term column contradicts the dates.

    One implementation, used by whichever readers fill `broker_term`. Written
    once because this repository has already shipped the same rule twice and
    watched the two copies answer differently for the same input.

    Rows whose broker said nothing are not disagreements. Fidelity says
    nothing on every row (a Roth is not classified for tax) yet still puts
    every figure in the long column; that shows up here as sixty-five notes,
    which is the correct amount of noise for an export that is wrong
    fifty-nine times.
    """
    return [
        f"{r.ticker} acquired {r.acquired_date} sold {r.sell_date}: broker says "
        f"{r.broker_term}, the dates say {r.term}; the dates are used"
        for r in rows
        if r.broker_term is not None and r.broker_term != r.term
    ]


def weighted_by_sale_date(
    rows: Sequence[GainLossRow],
) -> dict[tuple[str, str], float]:
    """Cost per share for each (ticker, sale date), weighted by shares.

    Format-agnostic, so it lives here rather than inside any one reader.

    Brokers report one row per tax lot; this database records one row per
    order, and a single order can consume several lots. So the lots are
    collapsed to the granularity the database actually has.

    Weighted by share count, not a mean of the per-share figures. On the
    E*TRADE data every lot sold on a given day happens to carry the same
    basis, so a mean would agree -- which is exactly why a test uses 1 share
    at 10 and 99 at 20, where the mean says 15 and the truth is 19.9.
    """
    totals: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        key = (r.ticker, r.sell_date.isoformat())
        cost, shares = totals.setdefault(key, [0.0, 0.0])
        totals[key] = [cost + r.cost_per_share * r.quantity, shares + r.quantity]
    return {k: c / s for k, (c, s) in totals.items() if s > 0}


# Populated by the reader modules below. A registry rather than a chain of
# `if fmt == ...`: that shape is what lets one broker's quirk leak into
# another's code path, and a spec scenario exists to forbid exactly that.
READERS: dict[str, Callable[[Any], list[GainLossRow]]] = {}

# Imported for their registration side effect, and last so READERS exists.
# noqa: E402 -- the ordering is the point.
from broker_readers import chase, etrade, fidelity  # noqa: E402,F401

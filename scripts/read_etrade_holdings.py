"""E*TRADE holdings export -> one cost basis and one share count.

NEVER WRITES TO THE DATABASE. `--merge-into` writes one CSV, the one you
name; nothing else touches the filesystem.

WHY THIS EXISTS. `broker-gl-readers` reads DISPOSAL reports, and
`correct_cost_basis_from_broker` says so outright: the export is a disposal
report, so the shares still held keep whatever basis the import gave them.
This reads the HOLDINGS report that covers those shares. The two describe
disjoint halves of one position and neither substitutes for the other.

Run:  cd backend && uv run python ../scripts/read_etrade_holdings.py <xlsx>
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

try:
    import openpyxl
except ImportError as exc:  # pragma: no cover - mirrors reconcile_cost_basis
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/read_etrade_holdings.py <xlsx>\n"
    ) from exc


class HoldingsUnusable(Exception):
    """The export cannot be used, so no number is produced at all."""


@dataclass(frozen=True)
class Batch:
    """One purchase lot or one vest tranche still held."""

    kind: str  # "espp" | "rsu"
    label: str
    shares: float
    #: Per-share cost basis. For ESPP this is min(grant FMV, purchase FMV)
    #: -- the lookback takes the lower of the two, and both are historical
    #: facts that never move. The broker's own `Est. Cost Basis` column is
    #: NOT read: it is recomputed from tax status and changes by itself
    #: when a lot becomes a qualifying disposition.
    basis: float
    #: Both FMVs, for ESPP only. Kept on the batch rather than collapsed into
    #: the basis so a test can see which columns were read.
    grant_fmv: Optional[float] = None
    purchase_fmv: Optional[float] = None


@dataclass(frozen=True)
class Holdings:
    symbol: str
    batches: list[Batch]

    @property
    def shares(self) -> float:
        """Sellable shares only -- what is actually held right now."""
        return sum(b.shares for b in self.batches)

    @property
    def avg_cost(self) -> float:
        """Weighted by shares.

        Batches with nothing sellable drop out of BOTH sides. Leaving one in
        the denominator alone would still report the right share count while
        quietly diluting the average.
        """
        held = [b for b in self.batches if b.shares > 0]
        total = sum(b.shares for b in held)
        if total == 0:
            raise HoldingsUnusable(
                "no sellable shares in this export -- there is no position "
                "to compute an average for"
            )
        return sum(b.shares * b.basis for b in held) / total


def _parse(value, where: str) -> float:
    """`$29.52` and `29.52` both occur in these columns. Never called direct."""
    try:
        return float(str(value).replace("$", "").replace(",", "").strip())
    except (TypeError, ValueError) as exc:
        raise HoldingsUnusable(
            f"{where}: {value!r} is not a number, so no cost basis is produced"
        ) from exc


def _shares(value, where: str) -> float:
    """A blank share count means zero shares held.

    Safe, and the reason is what zero DOES downstream: a batch with no
    shares drops out of BOTH sides of the weighted average, so a blank
    changes nothing rather than changing the answer quietly.
    """
    if value is None or str(value).strip() == "":
        return 0.0
    return _parse(value, where)


def _price(value, where: str) -> float:
    """A blank price is refused. It is NOT zero.

    The asymmetry with _shares is the entire point of having two functions.
    A batch whose basis reads blank still carries shares, so a 0.0 here
    enters the weighted average at $0 a share and pulls it down with nothing
    on screen to show it.

    This module had exactly that hole for one commit: a single gate carried
    the share column's sensible default into the FMV columns. Splitting them
    also makes the call site say which default applies -- `_number(row[16])`
    tells the reader nothing, `_price(row[16])` tells them everything.
    """
    if value is None or str(value).strip() == "":
        raise HoldingsUnusable(
            f"{where} is blank. A missing price is not a price of zero, and "
            "guessing one would quietly lower the weighted average."
        )
    return _parse(value, where)


def _require_headers(actual: list, expected: dict[int, str], sheet: str) -> None:
    """Positional reads need a name check behind them.

    The RSU sheet repeats column names, so columns are located by index --
    and an index is exactly what silently shifts when the broker adds or
    removes a column. Checking the name at each index turns that into a
    stop rather than a wrong number.
    """
    for idx, name in expected.items():
        got = actual[idx] if idx < len(actual) else None
        if (got or "") != name:
            raise HoldingsUnusable(
                f"{sheet} sheet: expected column {idx} to be {name!r}, "
                f"found {got!r}. The export's shape changed; refusing to "
                "read it by position."
            )


_ESPP_COLUMNS = {
    0: "Record Type",
    1: "Symbol",
    2: "Purchase Date",
    7: "Sellable Qty.",
    16: "Grant Date FMV",
    17: "Purchase Date FMV",
}


def _read_espp(ws) -> list[Batch]:
    # Headers are validated once, in read_holdings, before anything reads a
    # cell by index -- including the symbol scan, which reads column 1.
    rows = list(ws.iter_rows(values_only=True))
    out: list[Batch] = []
    for row in rows[1:]:
        if (row[0] or "").strip() != "Purchase":
            continue
        grant = _price(row[16], f"ESPP {row[2]} Grant Date FMV")
        purchase = _price(row[17], f"ESPP {row[2]} Purchase Date FMV")
        out.append(
            Batch(
                kind="espp",
                label=str(row[2]),
                shares=_shares(row[7], f"ESPP {row[2]} Sellable Qty."),
                # The lookback takes the lower of the two. Both are historical
                # facts, so this figure does not move when the lot's tax
                # status changes -- which is the whole reason the broker's own
                # estimate column is not read for ESPP.
                basis=min(grant, purchase),
                grant_fmv=grant,
                purchase_fmv=purchase,
            )
        )
    return out


# Located by INDEX, not by name, and the reason is in the header itself:
# `Sellable Qty.` occupies 9, 28 and 32, and `Est. Cost Basis (per share):`
# carries a trailing colon. A `{header: index}` map keeps only the last of
# each duplicate, so a name lookup reads a column nobody chose.
_RSU_COLUMNS = {
    0: "Record Type",
    32: "Sellable Qty.",
    35: "Est. Cost Basis (per share):",
}


def _read_rsu(ws) -> list[Batch]:
    rows = list(ws.iter_rows(values_only=True))
    out: list[Batch] = []
    for row in rows[1:]:
        # `Sellable Shares` lines only. `Grant` carries a cumulative vested
        # count that includes shares sold years ago, and `Vest Schedule` and
        # `Tax Withholding` describe events rather than holdings.
        if (row[0] or "").strip() != "Sellable Shares":
            continue
        out.append(
            Batch(
                kind="rsu",
                label=f"rsu batch @ {row[35]}",
                shares=_shares(row[32], "Restricted Stock Sellable Qty."),
                # The same column ESPP is forbidden to read, and deliberately
                # so: the prohibition is about which KIND of lot it moves for.
                # A holding period and a qualifying disposition exist only for
                # ESPP; an RSU is taxed at vest and its basis is fixed then.
                # There is also no alternative here -- Vest Date carries only
                # a date, Released Amount reads 0, and Sellable Est. Market
                # Value is today's price.
                basis=_price(row[35], "Restricted Stock Est. Cost Basis"),
            )
        )
    return out


def _one_symbol(ws, sheet: str) -> set[str]:
    rows = list(ws.iter_rows(values_only=True))
    return {
        str(r[1]).strip()
        for r in rows[1:]
        if (r[0] or "").strip() in ("Purchase", "Grant") and r[1]
    }


def merge_into(path, *, ticker: str, account: str, avg_cost: float) -> str:
    """Write one computed average into the row that already names the lot."""
    import csv
    import math

    # `nan <= 0` is False, so a naive positive check passes it through. It
    # would land in the sheet, spread through the reconciliation arithmetic
    # and end as a total no row explains.
    if not math.isfinite(avg_cost) or avg_cost <= 0:
        raise HoldingsUnusable(
            f"{avg_cost!r} is not a usable average cost; nothing was written"
        )

    csv_path = Path(path).expanduser()
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames or [])
        rows = list(reader)

    new = f"{avg_cost:.4f}"
    old = ""
    target = None
    for row in rows:
        if row["ticker"].strip() == ticker and row["account"].strip() == account:
            target = row
            break
    if target is None:
        # Exact match only, and no new row. `E*TRADE` against `ETRADE` cost a
        # debugging session here once; a fuzzy match would have written the
        # right number under the wrong key, and an appended row reconciles
        # against no lot at all.
        seen = sorted({r["account"].strip() for r in rows if r["ticker"].strip() == ticker})
        raise HoldingsUnusable(
            f"{csv_path} has no row for {ticker} in {account!r}. "
            f"Accounts listed for {ticker}: {', '.join(seen) or '(none)'}. "
            "Nothing was written -- names are matched exactly and no row is added."
        )
    # The provenance goes in beside the value, or nothing goes in. This
    # figure is min(grant FMV, purchase FMV) computed from a holdings export
    # and is DELIBERATELY unequal to the broker's own estimate column, which
    # is recomputed from tax status. Recorded without that label it reads as
    # a screen-read figure, and the next reader tries to verify it against a
    # number it was never meant to equal.
    #
    # Refused rather than repaired: adding the column here would rewrite
    # every line of a sheet the owner filled in by hand.
    if "basis_source" not in fields:
        raise HoldingsUnusable(
            f"{csv_path} has no basis_source column, so this figure cannot "
            "record where it came from. Add `basis_source` to the header "
            "(existing rows can be left blank -- blank means broker_sheet) "
            "and run this again. Nothing was written."
        )

    old = (target["broker_avg_cost"] or "").strip()
    target["broker_avg_cost"] = new
    target["basis_source"] = "computed_holdings"

    # Staged beside the sheet and moved over it only once the reconciler has
    # read the result back. The sheet is the owner's hand-filled work; a
    # write that lands a file its only consumer refuses would be reported
    # here as a success and discovered on the next reconciliation run.
    import os

    from reconcile_cost_basis import BrokerCostsUnusable, read_broker_costs

    staged = csv_path.with_name(csv_path.name + ".merging")
    with staged.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    try:
        read_broker_costs(staged)
    except BrokerCostsUnusable as exc:
        staged.unlink()
        raise HoldingsUnusable(
            f"the merged sheet would not read back: {exc}\n"
            f"{csv_path} is unchanged."
        ) from exc
    os.replace(staged, csv_path)

    # The old value goes in the report even when it is about to be replaced
    # by an identical one. This cell exists because a cost basis moved once
    # and nobody saw it; a quiet overwrite would repeat exactly that.
    return f"{ticker} in {account}: broker_avg_cost {old or '(empty)'} -> {new}"


def read_holdings(path) -> Holdings:
    # The first thing touched, and the first thing a caller can get wrong:
    # this path comes off a command line. A FileNotFoundError or BadZipFile
    # escaping from here would be the one refusal in this module that is not
    # a HoldingsUnusable.
    xlsx = Path(path).expanduser()
    try:
        book = openpyxl.load_workbook(xlsx, data_only=True)
    except Exception as exc:
        raise HoldingsUnusable(
            f"cannot open {xlsx} as an E*TRADE holdings export: "
            f"{exc.__class__.__name__}: {exc}"
        ) from exc
    missing = [n for n in ("ESPP", "Restricted Stock") if n not in book.sheetnames]
    if missing:
        raise HoldingsUnusable(
            f"export is missing sheet(s): {', '.join(missing)}. Both halves "
            "are needed -- a position is ESPP purchases plus vested RSUs, and "
            "averaging one alone silently reports the wrong basis."
        )
    espp_sheet, rsu_sheet = book["ESPP"], book["Restricted Stock"]

    # Shape first. Every check below reads a column by index, including the
    # symbol scan -- if the header moved, "column 1 is Symbol" is itself an
    # assumption that no longer holds, and validating the contents of a
    # sheet whose shape is wrong reports the wrong problem.
    _require_headers(
        [("" if c is None else str(c)) for c in next(espp_sheet.iter_rows(max_row=1, values_only=True))],
        _ESPP_COLUMNS, "ESPP",
    )
    _require_headers(
        [("" if c is None else str(c)) for c in next(rsu_sheet.iter_rows(max_row=1, values_only=True))],
        _RSU_COLUMNS, "Restricted Stock",
    )

    # Checked BEFORE any arithmetic. A weighted average is a statement about
    # one (ticker, account); averaging two symbols yields an entirely
    # ordinary number that nothing downstream could recognise as wrong.
    symbols = _one_symbol(espp_sheet, "ESPP") | _one_symbol(rsu_sheet, "Restricted Stock")
    if len(symbols) > 1:
        raise HoldingsUnusable(
            "this export covers more than one symbol "
            f"({', '.join(sorted(symbols))}); a weighted average is only "
            "meaningful for one position, so nothing is produced"
        )
    if not symbols:
        raise HoldingsUnusable("no holdings rows found in this export")

    batches = _read_espp(espp_sheet) + _read_rsu(rsu_sheet)
    return Holdings(symbol=symbols.pop(), batches=batches)


def format_holdings(holdings: Holdings) -> str:
    """Every batch, then the average -- in that order.

    The per-batch lines are not decoration. A weighted average stays
    entirely plausible while one batch carries a wrong basis, so the only
    way to catch that is to read the batches against the brokerage screen
    one line at a time.
    """
    out = [
        f"{holdings.symbol} — {len(holdings.batches)} batches in this export",
        "",
        f"{'kind':<5} {'batch':<24} {'shares':>12} {'basis':>12}",
    ]
    for b in sorted(holdings.batches, key=lambda b: (b.kind, b.label)):
        out.append(f"{b.kind:<5} {b.label:<24} {b.shares:>12,.4f} {b.basis:>12,.4f}")
    out.append("")
    out.append(
        f"{holdings.shares:,.4f} sellable shares at {holdings.avg_cost:,.4f} "
        "weighted average"
    )
    return "\n".join(out)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    # Explicit, because the account names and the em dash above are not
    # cp1252 and this runs on a Windows console. Without it the failure is a
    # UnicodeEncodeError raised from print -- after the work is done, so it
    # reads as a parsing problem rather than a terminal one.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description=(
            "Read an E*TRADE holdings export into one weighted average cost "
            "and one share count. Never touches the database."
        )
    )
    parser.add_argument("xlsx", help="the ByBenefitType_expanded.xlsx export")
    parser.add_argument(
        "--merge-into",
        metavar="CSV",
        default=None,
        help=(
            "Write the average into this reconciliation sheet's row for "
            "--ticker / --account. Overwrites, and prints the old value "
            "beside the new one."
        ),
    )
    parser.add_argument("--ticker", default=None, help="row to write (with --account)")
    parser.add_argument(
        "--account",
        default=None,
        help=(
            "Account name EXACTLY as the sheet spells it. The holdings file "
            "does not carry one, and no fuzzy matching is done."
        ),
    )
    args = parser.parse_args(argv)

    try:
        holdings = read_holdings(args.xlsx)
        print(format_holdings(holdings))
        if args.merge_into:
            if not args.ticker or not args.account:
                raise HoldingsUnusable(
                    "--merge-into needs both --ticker and --account; the "
                    "export names neither and neither is guessed."
                )
            print("")
            print(
                merge_into(
                    args.merge_into,
                    ticker=args.ticker,
                    account=args.account,
                    avg_cost=holdings.avg_cost,
                )
            )
    except HoldingsUnusable as exc:
        raise SystemExit(str(exc)) from exc
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    raise SystemExit(main())

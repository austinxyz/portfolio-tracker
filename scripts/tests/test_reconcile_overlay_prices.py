"""Comparing what we stored against what rwh-overlay recorded that day.

The overlay's portfolio run wrote a JSON snapshot per trading day, each
carrying a price per lot. Those files are an independent record of the same
closes, which makes them a control group we did not have to build.

DISAGREEMENT IS NOT FAILURE, and the exit code says so. The overlay took its
price from `yf.download(period="5d")["Close"].iloc[-1]` -- the last bar in a
window, filed under the day the script ran. Run after the close that equals
the close; run mid-session it is that moment's price. So a day that differs
is evidence about when the overlay ran, not evidence that this import is
wrong. A non-zero exit would train whoever runs it to ignore the output.

What IS a failure is being unable to read the inputs at all, because then
the report says nothing and looks the same as agreement.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from reconcile_overlay_prices import compare, load_overlay_prices


def _write_snapshot(directory: Path, day: str, prices: dict[str, float]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{day}.json").write_text(
        json.dumps({
            "generated": day,
            "lots": [
                {"ticker": t, "account": "Chase", "price": p}
                for t, p in prices.items()
            ],
        }),
        encoding="utf-8",
    )


class TestReadingTheSnapshots:
    def test_one_price_per_ticker_per_day(self, tmp_path):
        _write_snapshot(tmp_path, "2026-08-11", {"NVDA": 100.0, "AVGO": 400.0})
        _write_snapshot(tmp_path, "2026-08-12", {"NVDA": 101.0})

        got = load_overlay_prices(tmp_path)

        assert got == {
            ("NVDA", "2026-08-11"): 100.0,
            ("AVGO", "2026-08-11"): 400.0,
            ("NVDA", "2026-08-12"): 101.0,
        }

    def test_lots_with_no_price_are_skipped_not_zeroed(self, tmp_path):
        # A lot the overlay could not price carries null. Reading that as 0
        # would report a 100% disagreement against a perfectly good close.
        (tmp_path).mkdir(parents=True, exist_ok=True)
        (tmp_path / "2026-08-11.json").write_text(
            json.dumps({"generated": "2026-08-11", "lots": [
                {"ticker": "NVDA", "price": 100.0},
                {"ticker": "WOLF", "price": None},
            ]}),
            encoding="utf-8",
        )

        got = load_overlay_prices(tmp_path)

        assert got == {("NVDA", "2026-08-11"): 100.0}

    def test_a_missing_directory_is_an_error(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_overlay_prices(tmp_path / "nope")


class TestComparing:
    def test_agreement_and_disagreement_are_reported_separately(self):
        overlay = {("NVDA", "2026-08-11"): 100.0, ("NVDA", "2026-08-12"): 101.0}
        stored = {("NVDA", "2026-08-11"): 100.0, ("NVDA", "2026-08-12"): 101.55}

        report = compare(overlay, stored)

        assert report.agreed == [("NVDA", "2026-08-11")]
        assert [row.key for row in report.differed] == [("NVDA", "2026-08-12")]
        assert report.differed[0].delta == pytest.approx(0.55)

    def test_a_cent_of_rounding_is_not_a_disagreement(self):
        # Both sides carry two decimals; a difference below that is float
        # noise, and reporting it would bury the real ones.
        overlay = {("NVDA", "2026-08-11"): 100.0}
        stored = {("NVDA", "2026-08-11"): 100.004}

        report = compare(overlay, stored)

        assert report.agreed == [("NVDA", "2026-08-11")]
        assert report.differed == []

    def test_rows_only_one_side_has_are_listed_apart(self):
        # Neither "agreed" nor "differed": there is nothing to compare. The
        # overlay only ever priced tickers still held, so its absences are
        # expected and must not read as a mismatch.
        overlay = {("NVDA", "2026-08-11"): 100.0}
        stored = {("AVGO", "2026-08-11"): 400.0}

        report = compare(overlay, stored)

        assert report.agreed == []
        assert report.differed == []
        assert report.overlay_only == [("NVDA", "2026-08-11")]
        assert report.stored_only == [("AVGO", "2026-08-11")]


class TestTheDocumentedInvocation:
    def test_the_command_in_the_docstring_actually_runs(self):
        # A subprocess, not an in-process call: scripts/ tests get sys.path
        # fixed up by conftest, so an import that only works under pytest
        # looks identical to one that works. A contract in this repo once
        # promised an invocation that could not run at all, with 28 green
        # tests behind it.
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable,
             str(repo / "scripts" / "reconcile_overlay_prices.py"), "--help"],
            cwd=repo / "backend", capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--overlay-dir" in result.stdout


class TestExitCodes:
    def test_total_disagreement_still_exits_zero(self, tmp_path, monkeypatch):
        # The whole point. A non-zero exit here would train the operator to
        # ignore this script, and disagreement is expected information --
        # it says the overlay ran mid-session that day.
        import reconcile_overlay_prices as mod

        _write_snapshot(tmp_path, "2026-08-11", {"NVDA": 100.0})
        monkeypatch.setattr(
            mod, "load_stored_prices",
            lambda start, end: {("NVDA", "2026-08-11"): 175.0},
        )

        assert mod.main(["--overlay-dir", str(tmp_path)]) == 0

    def test_an_unreadable_overlay_directory_exits_nonzero(self, tmp_path):
        # This one IS a failure: a report built from no input looks exactly
        # like a report showing agreement.
        import reconcile_overlay_prices as mod

        assert mod.main(["--overlay-dir", str(tmp_path / "nope")]) == 1

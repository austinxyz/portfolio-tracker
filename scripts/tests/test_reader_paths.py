"""A `~` in the path has to mean the home directory, in every reader.

The runbook writes `~/Downloads/realizedGainOrLoss.csv` because that is how
the path is written everywhere else. PowerShell does NOT expand `~` when
passing an argument to a native executable -- bash does -- so Python
receives the tilde literally, and `Path("~/Downloads/x.csv").is_file()` is
False.

The failure is the bad kind: the reader's own refusal fires, and it says
"gain & loss export not found at ~\\Downloads\\realizedGainOrLoss.csv" --
a message about a missing file, printed for a file that is sitting exactly
where it says. Nothing in it points at the shell.

One case per reader, because expansion happens at each reader's entry
point: E*TRADE opens its own workbook and the two csv readers share
`read_csv_rows`, so a single test would pass with half of them broken.
"""

import pytest

from broker_readers import BrokerGLUnusable, chase, etrade, fidelity
from conftest import CHASE_HEADERS, CHASE_ROWS, FIDELITY_HEADERS, FIDELITY_ROWS


@pytest.fixture()
def fake_home(tmp_path, monkeypatch):
    """Point `~` at a temp directory, so the test does not read a real one."""
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows
    monkeypatch.setenv("HOME", str(home))         # everywhere else
    return home


class TestATildeIsExpanded:
    def test_chase(self, fake_home):
        from conftest import _write_csv

        _write_csv(fake_home / "Downloads" / "gl.csv", CHASE_HEADERS, CHASE_ROWS)
        assert len(chase.read("~/Downloads/gl.csv")) == 4

    def test_fidelity(self, fake_home):
        from conftest import _write_csv

        _write_csv(
            fake_home / "Downloads" / "lots.csv", FIDELITY_HEADERS, FIDELITY_ROWS
        )
        rows, refused = fidelity.read_with_refusals("~/Downloads/lots.csv")
        assert len(rows) == 2 and len(refused) == 1

    def test_etrade(self, fake_home, etrade_workbook):
        import shutil

        target = fake_home / "Downloads" / "G&L_Expanded.xlsx"
        shutil.copy(etrade_workbook, target)
        assert len(etrade.read("~/Downloads/G&L_Expanded.xlsx")) == 5


class TestAGenuinelyMissingFileStillRefuses:
    """The control. Expanding `~` must not turn a missing file into a pass."""

    def test_chase(self, fake_home):
        with pytest.raises(BrokerGLUnusable, match="not found"):
            chase.read("~/Downloads/not-here.csv")

    def test_etrade(self, fake_home):
        with pytest.raises(BrokerGLUnusable, match="not found"):
            etrade.read("~/Downloads/not-here.xlsx")

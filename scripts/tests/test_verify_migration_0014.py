"""Static checks on migration 0014 and the two files that restate it.

`verify_migration_0014.py` needs a real Postgres and is run by hand (that is
how every `verify_migration_*.py` in this repo works). What CAN be checked
without a database is the thing most likely to drift: the constraint's NAME
and its VALUE SET are one fact written in three files -- the migration,
`backend/app/models.py`, and the verifier.

0005 shipped a constraint whose auto-generated name drifted from the model's,
and nothing noticed until a later migration tried to drop it by name and
failed in production only. A verifier looking for a name the migration never
creates reports a healthy database that has no constraint at all.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = ROOT / "supabase" / "migrations" / "0014_add_trades_kind.sql"
MODELS = ROOT / "backend" / "app" / "models.py"
VERIFIER = ROOT / "scripts" / "verify_migration_0014.py"


def _named_constraints(sql: str) -> dict[str, str]:
    """{constraint name: its check expression}, from `add constraint` statements."""
    out: dict[str, str] = {}
    for match in re.finditer(
        r"add\s+constraint\s+(\w+)\s+check\s*\((.*?)\)\s*;",
        sql,
        re.IGNORECASE | re.DOTALL,
    ):
        name, expression = match.groups()
        out[name] = " ".join(expression.split()).lower()
    return out


def _quoted_values(expression: str) -> set[str]:
    """Both quote styles: the SQL spellings use ', the Python tuple uses ".

    Written for one style first, which made the verifier's values come back
    empty and the comparison read as "the verifier declares nothing" rather
    than "the matcher cannot see it".
    """
    return set(re.findall(r"""['"]([^'"]*)['"]""", expression))


class TestTheMigrationDeclaresTheConstraint:
    def test_the_constraint_is_named_not_auto_generated(self):
        # An inline `check (...)` on the column would work and would be
        # auto-named by Postgres. That is the 0005 drift.
        assert "trades_kind_values" in _named_constraints(
            MIGRATION.read_text(encoding="utf-8")
        )

    def test_the_column_is_added_as_text(self):
        sql = MIGRATION.read_text(encoding="utf-8").lower()
        assert re.search(r"add\s+column\s+kind\s+text", sql)

    def test_the_migration_backfills_nothing(self):
        # The four vests are written by scripts/backfill_trade_kind.py, which
        # prints its reconciliation before committing and is dry-run by
        # default. A migration can do neither.
        sql = MIGRATION.read_text(encoding="utf-8").lower()
        assert "update trades" not in sql


class TestTheThreeFilesAgree:
    """The name and the value set, compared across all three spellings."""

    def test_the_model_declares_the_same_constraint_name(self):
        assert "trades_kind_values" in MODELS.read_text(encoding="utf-8")

    def test_the_verifier_looks_for_the_name_the_migration_creates(self):
        created = set(_named_constraints(MIGRATION.read_text(encoding="utf-8")))
        looked_for = re.search(
            r'^CONSTRAINT\s*=\s*"([^"]+)"', VERIFIER.read_text(encoding="utf-8"), re.M
        )
        assert looked_for is not None, "verifier has no CONSTRAINT constant to compare"
        assert looked_for.group(1) in created

    def test_the_value_set_is_the_same_in_all_three(self):
        # Equality, not containment. `set(a) >= set(b)` passes when the
        # verifier checks a subset -- and a verifier that probes half the
        # legal values reports a constraint it never fully exercised.
        migration_values = _quoted_values(
            _named_constraints(MIGRATION.read_text(encoding="utf-8"))["trades_kind_values"]
        )
        model_line = re.search(
            r'"kind is null or kind in \(([^)]*)\)"', MODELS.read_text(encoding="utf-8")
        )
        assert model_line is not None, "models.py does not declare the kind CHECK"
        model_values = _quoted_values(model_line.group(1))

        verifier_line = re.search(
            r"^LEGAL_KINDS\s*=\s*\(([^)]*)\)", VERIFIER.read_text(encoding="utf-8"), re.M
        )
        assert verifier_line is not None, "verifier has no LEGAL_KINDS constant"
        verifier_values = _quoted_values(verifier_line.group(1))

        assert migration_values == model_values == verifier_values == {"rsu_vest"}

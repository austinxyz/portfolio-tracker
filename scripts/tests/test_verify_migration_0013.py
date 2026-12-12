"""Static checks on migration 0013 and the script that verifies it.

`verify_migration_0013.py` itself needs a real Postgres and is run by hand
(that is how every other `verify_migration_*.py` in this repo works). What
CAN be checked without a database is the thing most likely to drift: the
script and the migration are two implementations of one fact -- the names
of the indexes -- and this repository has already shipped a case where a
guard grew on only one of two implementations and the two disagreed.

So: read both files, extract the names each one commits to, and compare.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATION = ROOT / "supabase" / "migrations" / "0013_add_trades_indexes.sql"
VERIFIER = ROOT / "scripts" / "verify_migration_0013.py"


def _created_indexes(sql: str) -> dict[str, str]:
    """{index name: the column list it covers}, from `create index` statements."""
    out: dict[str, str] = {}
    for match in re.finditer(
        r"create\s+index\s+(?:if\s+not\s+exists\s+)?(\w+)\s+on\s+(\w+)\s*\(([^)]*)\)",
        sql,
        re.IGNORECASE,
    ):
        name, table, cols = match.groups()
        assert table.lower() == "trades", f"{name} is on {table}, not trades"
        out[name] = " ".join(cols.split()).lower()
    return out


class TestTheMigrationDeclaresBothIndexes:
    def test_covers_the_default_ordering(self):
        # `trade_date desc, created_at desc` is the ledger's declared order
        # (created_at is the documented tiebreaker). An index on trade_date
        # alone still leaves the tiebreak to a sort.
        covered = _created_indexes(MIGRATION.read_text(encoding="utf-8")).values()
        assert any(
            "trade_date desc" in c and "created_at desc" in c for c in covered
        ), f"no index covers the default ordering; found {list(covered)}"

    def test_covers_the_lot_join(self):
        # Every row of the ledger resolves ticker and account through lots.
        covered = _created_indexes(MIGRATION.read_text(encoding="utf-8")).values()
        assert any(c == "lot_id" for c in covered), (
            f"no index covers lot_id; found {list(covered)}"
        )


class TestTheVerifierAndTheMigrationAgree:
    def test_the_verifier_checks_exactly_the_indexes_the_migration_creates(self):
        # The drift this file exists for. A verifier looking for
        # `idx_trades_date` while the migration creates `idx_trades_trade_date`
        # passes its own reading of the world and reports a healthy database
        # that has no index at all.
        created = set(_created_indexes(MIGRATION.read_text(encoding="utf-8")))

        import verify_migration_0013 as verifier

        assert set(verifier.EXPECTED_INDEXES) == created, (
            f"verifier expects {sorted(verifier.EXPECTED_INDEXES)}, "
            f"migration creates {sorted(created)}"
        )


class TestTheVerifierLeavesTheDatabaseAsItFoundIt:
    def test_it_rolls_back_and_never_commits(self):
        # "Repeatable and changes no data" is structural here: the script
        # applies the migration inside a transaction to inspect it, so the
        # rollback is the only thing standing between an inspection and a
        # write. A stray commit() would make the first run change the schema
        # and the second run a different question entirely.
        source = VERIFIER.read_text(encoding="utf-8")

        assert "conn.rollback()" in source
        assert "conn.commit()" not in source
        assert "autocommit = True" not in source

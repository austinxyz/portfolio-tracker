"""Run migration 0014 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
shipped a file whose multi-line strings concatenated wrongly -- invisible on
the page, fatal on execution.

ROW COUNT IS PRINTED FIRST, before any conclusion. Local and production
differ there, and a script's own output cannot say which database it reached
-- that is the thing being established. On 2026-08-19 a verifier reported
"130 rows" against what was believed to be the local container, which held
141: DATABASE_URL was still carrying a production value from an earlier
command. The count is the cheapest evidence available, so it goes first.

Asserted inside the transaction and before rolling back:

  * the column exists and is text
  * the constraint exists under the name this script, the migration and
    models.py all agree on (`scripts/tests/test_verify_migration_0014.py`
    pins that agreement -- a verifier looking for a name the migration never
    creates reports a healthy database that has no constraint)
  * the constraint BEHAVES: an unknown kind is rejected, NULL and
    'rsu_vest' are accepted. Existence is not enough -- a CHECK widened to
    `(true)` still exists under its name.
  * no row of `trades` moved: same count, same summed shares, and every
    kind still NULL (this migration backfills nothing; that is the
    backfill script's job, because a migration cannot be dry-run)

Run:  cd backend && uv run python ../scripts/verify_migration_0014.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0014_add_trades_kind.sql"

# The name this script looks for, and the values it expects to be legal.
# Module constants so a test can compare them against what the migration
# actually declares: one fact written in three files (here, the migration,
# and models.py), and 0005 shipped a constraint whose name drifted from the
# model's, unnoticed until a later migration failed in production only.
CONSTRAINT = "trades_kind_values"
COLUMN = "kind"
LEGAL_KINDS = ("rsu_vest",)


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / "backend" / ".env")
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit(
            "DATABASE_URL is not set. This check needs a real Postgres; "
            "SQLite does not report constraint definitions the same way."
        )
    return url


def _a_lot_id(cur) -> str | None:
    cur.execute("select id from lots limit 1")
    row = cur.fetchone()
    return row[0] if row else None


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import psycopg2

    sql = MIGRATION.read_text(encoding="utf-8")
    conn = psycopg2.connect(_database_url())
    conn.autocommit = False
    failures: list[str] = []
    try:
        with conn.cursor() as cur:
            # FIRST, before anything else is printed. See the module docstring.
            cur.execute("select count(*), coalesce(sum(shares), 0) from trades")
            rows_before, shares_before = cur.fetchone()
            print(f"  trades before: {rows_before} rows")

            cur.execute(sql)

            cur.execute(
                "select data_type from information_schema.columns "
                "where table_name = 'trades' and column_name = %s",
                (COLUMN,),
            )
            found = cur.fetchone()
            if found is None:
                failures.append(f"trades.{COLUMN} was not created")
            else:
                print(f"  trades.{COLUMN}: {found[0]}")
                if found[0] != "text":
                    failures.append(f"trades.{COLUMN} is {found[0]}, expected text")

            cur.execute(
                "select pg_get_constraintdef(oid) from pg_constraint "
                "where conname = %s and conrelid = 'trades'::regclass",
                (CONSTRAINT,),
            )
            definition = cur.fetchone()
            if definition is None:
                failures.append(f"constraint {CONSTRAINT} missing")
            else:
                print(f"  {CONSTRAINT}: {definition[0]}")

            # BEHAVIOUR, not just existence. A CHECK widened to (true) still
            # exists under its name and still prints a definition; only
            # feeding it a bad value tells them apart.
            lot_id = _a_lot_id(cur)
            if lot_id is None:
                print("  !! no lots in this database -- skipped the behaviour probes")
                failures.append("cannot probe the constraint: trades has no lot to hang a row on")
            else:
                insert = (
                    "insert into trades (id, lot_id, action, shares, price, "
                    "trade_date, kind) values (gen_random_uuid(), %s, 'buy', 1, 1, "
                    "current_date, %s)"
                )
                for legal in (None, *LEGAL_KINDS):
                    cur.execute("savepoint probe")
                    try:
                        cur.execute(insert, (lot_id, legal))
                        print(f"  accepts kind={legal!r}")
                    except psycopg2.errors.CheckViolation:
                        failures.append(f"{CONSTRAINT} rejected the legal kind {legal!r}")
                    finally:
                        cur.execute("rollback to savepoint probe")

                cur.execute("savepoint probe")
                try:
                    cur.execute(insert, (lot_id, "espp"))
                    failures.append(f"{CONSTRAINT} accepted an unknown kind")
                except psycopg2.errors.CheckViolation:
                    print("  rejects kind='espp'")
                finally:
                    cur.execute("rollback to savepoint probe")

            cur.execute(
                "select count(*), coalesce(sum(shares), 0), "
                "count(*) filter (where kind is not null) from trades"
            )
            rows_after, shares_after, tagged = cur.fetchone()
            if (rows_after, shares_after) != (rows_before, shares_before):
                failures.append("adding a column changed trade data")
            elif tagged:
                failures.append(
                    f"{tagged} rows already carry a kind; this migration backfills none"
                )
            else:
                print("  trades unchanged: same count, same shares, every kind NULL")
    finally:
        conn.rollback()
        conn.close()
        print("  rolled back -- the database is as it was found")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"\n0014 runs: trades.{COLUMN} exists and {CONSTRAINT} rejects what it should.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

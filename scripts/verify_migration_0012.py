"""Run migration 0012 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
shipped a file whose multi-line strings concatenated wrongly (invisible on
the page, fatal on execution), and 0005 failed for real by adding a
constraint before the rows it constrains were ready.

Asserted inside the transaction and before rolling back:

  * `ticker_buckets` exists, `ticker` is the PRIMARY KEY -- that key is the
    whole design. A unique index would do the same job; a plain index would
    not, and the difference is invisible until two rows for one ticker
    already exist.
  * the CHECK exists under the name models.py declares, and refuses an
    eighth value while accepting all seven
  * `lots.stock_type` is GONE. It was NULL for every row, so nothing is
    lost -- but the drop has to actually happen, because the reason for
    dropping it is that its name invites the next reader to fill it in.
  * dropping it changed no lot: same row count, same avg_cost total

Run:  cd backend && uv run python ../scripts/verify_migration_0012.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0012_add_ticker_buckets.sql"

CONSTRAINT = "ticker_buckets_bucket_values"
BUCKETS = ("broad", "blue_chip", "thematic", "speculative",
           "locked", "china", "leveraged")

# The local container has been found sitting behind production before -- at
# 0006, with 0007 and 0008 never applied to it. Anything missing is applied
# inside the same transaction and rolled back with everything else, so the
# dev database is left exactly as found while the check still runs against
# the shape production has.
PREREQUISITES = [
    (
        "0011_add_avg_cost_source.sql",
        "select 1 from information_schema.columns where table_name = 'lots' "
        "and column_name = 'avg_cost_source'",
    ),
]


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / "backend" / ".env")
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit(
            "DATABASE_URL is not set. This check needs a real Postgres; "
            "SQLite does not enforce the same things."
        )
    return url


def _refuses(cur, sql: str, params: tuple) -> bool:
    """True when Postgres rejects the insert. Uses a savepoint.

    Without one the failed statement aborts the whole transaction and every
    later check reports "current transaction is aborted" -- which reads like
    the migration broke rather than the constraint working.
    """
    import psycopg2

    cur.execute("savepoint probe")
    try:
        cur.execute(sql, params)
    except (psycopg2.errors.CheckViolation, psycopg2.errors.UniqueViolation,
            psycopg2.errors.NotNullViolation):
        cur.execute("rollback to savepoint probe")
        return True
    cur.execute("rollback to savepoint probe")
    return False


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import psycopg2

    sql = MIGRATION.read_text(encoding="utf-8")
    conn = psycopg2.connect(_database_url())
    conn.autocommit = False
    failures: list[str] = []
    try:
        with conn.cursor() as cur:
            for filename, already_applied in PREREQUISITES:
                cur.execute(already_applied)
                if cur.fetchone() is None:
                    print(f"  applying missing prerequisite {filename}")
                    cur.execute((MIGRATIONS / filename).read_text(encoding="utf-8"))

            cur.execute("select count(*), sum(avg_cost) from lots")
            lots_before, cost_before = cur.fetchone()

            cur.execute(sql)

            cur.execute(
                "select column_name, data_type from information_schema.columns "
                "where table_name = 'ticker_buckets' order by ordinal_position"
            )
            cols = cur.fetchall()
            print(f"  ticker_buckets: {cols}")
            if [c[0] for c in cols] != ["ticker", "bucket"]:
                failures.append(f"unexpected columns: {cols}")

            # The primary key, by name of constraint type. A plain index
            # would let a second row for one ticker in, which is the single
            # state this whole design exists to make unwritable.
            cur.execute(
                "select a.attname from pg_index i "
                "join pg_attribute a on a.attrelid = i.indrelid "
                "and a.attnum = any(i.indkey) "
                "where i.indrelid = 'ticker_buckets'::regclass and i.indisprimary"
            )
            pk = [r[0] for r in cur.fetchall()]
            print(f"  primary key: {pk}")
            if pk != ["ticker"]:
                failures.append(f"primary key is {pk}, expected ['ticker']")

            cur.execute(
                "select conname from pg_constraint "
                "where conrelid = 'ticker_buckets'::regclass and contype = 'c'"
            )
            names = {r[0] for r in cur.fetchall()}
            if CONSTRAINT not in names:
                failures.append(f"constraint {CONSTRAINT} missing; found {sorted(names)}")

            cur.execute(
                "select 1 from information_schema.columns "
                "where table_name = 'lots' and column_name = 'stock_type'"
            )
            if cur.fetchone() is not None:
                failures.append("lots.stock_type still exists")
            else:
                print("  lots.stock_type: dropped")

            cur.execute("select count(*), sum(avg_cost) from lots")
            lots_after, cost_after = cur.fetchone()
            print(f"  lots {lots_before} -> {lots_after}, avg_cost total unchanged: "
                  f"{cost_before == cost_after}")
            if (lots_after, cost_after) != (lots_before, cost_before):
                failures.append("dropping the column changed lot data")

            insert = "insert into ticker_buckets (ticker, bucket) values (%s, %s)"
            for bucket in BUCKETS:
                if _refuses(cur, insert, (f"ZZ{bucket[:2].upper()}", bucket)):
                    failures.append(f"{bucket} was refused but is one of the seven")
            print(f"  all seven accepted: {len(failures) == 0}")

            for label, params, should_refuse in [
                ("an eighth value", ("ZZZZ", "other"), True),
                ("empty string", ("ZZZY", ""), True),
            ]:
                refused = _refuses(cur, insert, params)
                print(f"    {label:<20} {'refused' if refused else 'accepted'}")
                if refused != should_refuse:
                    failures.append(f"{label}: expected refused, was accepted")

            # The primary key, exercised rather than merely inspected.
            cur.execute(insert, ("ZZDUP", "china"))
            if not _refuses(cur, insert, ("ZZDUP", "blue_chip")):
                failures.append("a second row for one ticker was accepted")
            else:
                print("    a second row for one ticker  refused")
    finally:
        conn.rollback()
        conn.close()
        print("  rolled back -- the database is as it was found")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\n0012 runs: one bucket per ticker, seven values, stock_type gone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

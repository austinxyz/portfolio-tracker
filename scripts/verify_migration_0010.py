"""Run migration 0010 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
shipped a file whose multi-line strings concatenated wrongly (invisible on
the page, fatal on execution) and one whose comment claimed a column type it
had never checked.

Asserted inside the transaction, before rolling back:

  * the column exists and is `text` -- matching cost_basis_source, the
    column this one is modelled on
  * it is NULLABLE. The whole design rests on NULL meaning "genuinely
    unknown"; a NOT NULL here would have no honest value for the rows that
    predate it.
  * the CHECK exists under the name models.py declares, character for
    character. A drift is invisible until a later migration drops it by name.
  * the migration changed no data -- every pre-existing row still reads NULL.
  * the constraint actually refuses a bad value on Postgres. The model tests
    prove it on SQLite, which is a different engine.

Run:  cd backend && uv run python ../scripts/verify_migration_0010.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0010_add_price_source.sql"

CONSTRAINT = "prices_price_source_values"

# The local container has been found sitting behind production before -- at
# 0006, with 0007 and 0008 never applied to it. Anything missing is applied
# inside the same transaction and rolled back with everything else, so the
# dev database is left exactly as found while the check still runs against
# the shape production has.
PREREQUISITES = [
    (
        "0007_widen_cost_basis_source.sql",
        "select 1 from pg_constraint where conname = "
        "'trades_cost_basis_source_values' and pg_get_constraintdef(oid) "
        "like '%broker_gl%'",
    ),
    (
        "0008_widen_baseline_source.sql",
        "select 1 from pg_constraint where conname = "
        "'annual_baselines_source_values' and pg_get_constraintdef(oid) "
        "not like '%= ''jan1_statement''::text%'",
    ),
    (
        "0009_add_broker_term_columns.sql",
        "select 1 from information_schema.columns where table_name = 'trades' "
        "and column_name = 'cost_basis_broker'",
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

    NotNullViolation is caught alongside CheckViolation so that a column
    wrongly declared NOT NULL produces a reported failure rather than a
    traceback -- the nullable assertion above already names the real problem,
    and a crash here would bury it.

    Without one the failed statement aborts the whole transaction and every
    later check reports "current transaction is aborted" -- which reads like
    the migration broke rather than the constraint working.
    """
    import psycopg2

    cur.execute("savepoint probe")
    try:
        cur.execute(sql, params)
    except (psycopg2.errors.CheckViolation, psycopg2.errors.NotNullViolation):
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

            cur.execute("select count(*) from prices")
            rows_before = cur.fetchone()[0]

            cur.execute(sql)

            cur.execute(
                "select data_type, is_nullable from information_schema.columns "
                "where table_name = 'prices' and column_name = 'price_source'"
            )
            row = cur.fetchone()
            if row is None:
                failures.append("price_source was not added")
            else:
                kind, nullable = row
                print(f"  prices.price_source     {kind}, nullable={nullable}")
                if kind != "text":
                    failures.append(f"price_source is {kind}, expected text")
                if nullable != "YES":
                    failures.append(
                        "price_source is NOT NULL; the design needs NULL to mean "
                        "'genuinely unknown' for rows that predate the column"
                    )

            # The neighbours, read from the live catalogue rather than trusted
            # from a comment -- 0004 skipped exactly this check.
            cur.execute(
                "select column_name, data_type from information_schema.columns "
                "where table_name = 'prices' order by ordinal_position"
            )
            for name, kind in cur.fetchall():
                print(f"    prices.{name:<16} {kind}")

            cur.execute(
                "select conname from pg_constraint "
                "where conrelid = 'prices'::regclass and contype = 'c'"
            )
            names = {r[0] for r in cur.fetchall()}
            if CONSTRAINT not in names:
                failures.append(
                    f"constraint {CONSTRAINT} missing; found {sorted(names)}"
                )

            cur.execute("select count(*) from prices where price_source is not null")
            labelled = cur.fetchone()[0]
            print(f"  rows before={rows_before}, rows with a source after={labelled}")
            if labelled:
                failures.append(
                    f"{labelled} rows got a source; this migration must change no data"
                )

            insert = (
                "insert into prices (ticker, as_of_date, price, price_source) "
                "values (%s, current_date, 1.0, %s)"
            )
            probes = [
                ("history", ("ZZTEST", "history"), False),
                ("manual", ("ZZTEST", "manual"), False),
                ("null", ("ZZTEST", None), False),
                ("guesswork", ("ZZTEST", "guesswork"), True),
            ]
            for label, params, should_refuse in probes:
                refused = _refuses(cur, insert, params)
                print(f"  {label:<12} {'refused' if refused else 'accepted'}")
                if refused != should_refuse:
                    failures.append(
                        f"{label}: expected "
                        f"{'refusal' if should_refuse else 'acceptance'}"
                    )
    finally:
        # Always. The point is to have executed it, not to have kept it.
        conn.rollback()
        conn.close()

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\n0010 executed against a real Postgres and rolled back; all checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

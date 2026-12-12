"""Run migration 0011 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
shipped a file whose multi-line strings concatenated wrongly (invisible on
the page, fatal on execution), and 0005 failed for real by adding a pairing
constraint before backfilling the rows it constrains.

That ordering is the main thing checked here, and it cannot be checked by
reading: the local container holds 63 lots that all carry an avg_cost and
none of which carry a source yet. If the backfill ran after the constraints,
this script stops with "check constraint ... is violated by some row".

Also asserted, inside the transaction and before rolling back:

  * both columns exist, `text` and `date`, both NULLABLE -- the design rests
    on NULL meaning "this lot has no recorded cost at all"
  * all three constraints exist under the names models.py declares, since a
    name that drifts is only discovered when a later migration drops it
  * the three-valued-logic branch: a row with NO source and a checked-on
    date must be refused. Written as a bare comparison it is accepted.
  * no avg_cost VALUE moved -- this migration labels, it does not correct

Run:  cd backend && uv run python ../scripts/verify_migration_0011.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0011_add_avg_cost_source.sql"

CONSTRAINTS = {
    "lots_avg_cost_and_source_together",
    "lots_avg_cost_source_values",
    "lots_avg_cost_as_of_only_when_checked",
}

# The local container has been found sitting behind production before -- at
# 0006, with 0007 and 0008 never applied to it. Anything missing is applied
# inside the same transaction and rolled back with everything else, so the
# dev database is left exactly as found while the check still runs against
# the shape production has.
PREREQUISITES = [
    (
        "0009_add_broker_term_columns.sql",
        "select 1 from information_schema.columns where table_name = 'trades' "
        "and column_name = 'cost_basis_broker'",
    ),
    (
        "0010_add_price_source.sql",
        "select 1 from information_schema.columns where table_name = 'prices' "
        "and column_name = 'price_source'",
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

            cur.execute("select count(*), count(avg_cost), sum(avg_cost) from lots")
            rows_before, priced_before, total_before = cur.fetchone()

            # The run itself. A backfill placed after the constraints raises
            # here, on rows that already exist.
            cur.execute(sql)

            for column, expected in (("avg_cost_source", "text"),
                                     ("avg_cost_as_of", "date")):
                cur.execute(
                    "select data_type, is_nullable from information_schema.columns "
                    "where table_name = 'lots' and column_name = %s", (column,)
                )
                row = cur.fetchone()
                if row is None:
                    failures.append(f"{column} was not added")
                    continue
                kind, nullable = row
                print(f"  lots.{column:<18} {kind}, nullable={nullable}")
                if kind != expected:
                    failures.append(f"{column} is {kind}, expected {expected}")
                if nullable != "YES":
                    failures.append(
                        f"{column} is NOT NULL; a lot with no recorded cost must "
                        "be able to leave both empty"
                    )

            cur.execute(
                "select conname from pg_constraint "
                "where conrelid = 'lots'::regclass and contype = 'c'"
            )
            names = {r[0] for r in cur.fetchall()}
            missing = CONSTRAINTS - names
            if missing:
                failures.append(
                    f"constraints missing: {sorted(missing)}; found {sorted(names)}"
                )

            cur.execute(
                "select count(*), count(avg_cost), sum(avg_cost), "
                "count(*) filter (where avg_cost_source = 'markdown'), "
                "count(avg_cost_as_of) from lots"
            )
            rows_after, priced_after, total_after, labelled, dated = cur.fetchone()
            print(
                f"  rows {rows_before} -> {rows_after}, with a cost "
                f"{priced_before} -> {priced_after}, labelled markdown={labelled}, "
                f"dated={dated}"
            )
            if (rows_after, priced_after) != (rows_before, priced_before):
                failures.append("the migration changed which rows carry a cost")
            if total_after != total_before:
                failures.append(
                    f"avg_cost values moved ({total_before} -> {total_after}); "
                    "this migration labels, it does not correct"
                )
            if labelled != priced_before:
                failures.append(
                    f"{labelled} rows labelled but {priced_before} carry a cost"
                )
            if dated:
                failures.append(f"{dated} rows got a checked-on date; none should")

            cur.execute("select id from accounts limit 1")
            account = cur.fetchone()[0]
            insert = (
                "insert into lots (id, user_id, account_id, ticker, current_shares, "
                "avg_cost, avg_cost_source, avg_cost_as_of) values "
                "(gen_random_uuid(), 'zz-probe', %s, 'ZZTEST', 1, %s, %s, %s)"
            )
            probes = [
                ("cost with a source", (account, 10.0, "markdown", None), False),
                ("neither", (account, None, None, None), False),
                ("dated broker_sheet", (account, 10.0, "broker_sheet", "2026-08-17"), False),
                ("cost with no source", (account, 10.0, None, None), True),
                ("source with no cost", (account, None, "markdown", None), True),
                ("a fifth value", (account, 10.0, "guessed", None), True),
                ("recorded carrying a date", (account, 10.0, "recorded", "2026-08-17"), True),
                ("broker_sheet with no date", (account, 10.0, "broker_sheet", None), True),
                # THE three-valued-logic branch. A bare comparison accepts it.
                ("no source, but a date", (account, None, None, "2026-08-17"), True),
            ]
            for label, params, should_refuse in probes:
                refused = _refuses(cur, insert, params)
                mark = "refused" if refused else "accepted"
                print(f"    {label:<28} {mark}")
                if refused != should_refuse:
                    failures.append(
                        f"{label}: {mark}, expected "
                        f"{'refused' if should_refuse else 'accepted'}"
                    )
    finally:
        conn.rollback()
        conn.close()
        print("  rolled back -- the database is as it was found")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\n0011 runs, and every constraint refuses exactly what it should.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Run migration 0009 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
already shipped a file whose multi-line strings were concatenated wrongly --
invisible on the page, fatal on execution -- and one whose comment claimed a
column type it had never checked.

So this executes the real file inside a transaction and then rolls back,
leaving the database exactly as it was. What it asserts afterwards, while
still inside that transaction:

  * both money columns came out `numeric`, not `double precision`. 0004 used
    the wrong one here and said otherwise in a comment.
  * they match the type of the money columns already on `trades`, read from
    the live catalogue rather than from 0001_init.sql by eye.
  * the two constraints exist under the names models.py declares, character
    for character. A name drift is invisible until a later migration tries
    to drop one and fails in production only.
  * the pairing constraint actually refuses both bad states, on Postgres.
    The model tests prove it on SQLite, which is a different engine with
    different NULL handling in CHECK expressions.

Run:  cd backend && uv run python ../scripts/verify_migration_0009.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0009_add_broker_term_columns.sql"

# The local container was found sitting at 0006 -- 0007 and 0008 had never
# been run against it. That matters more than it looks: 0009's whole subject
# is the 'broker_gl' rows, and 'broker_gl' is a value 0007 adds. Verifying
# against a database that predates it would exercise a schema nobody has.
#
# So any prerequisite the database is missing is applied INSIDE the same
# transaction and rolled back with everything else. The dev database is left
# exactly as it was found, and the check still runs against the shape
# production actually has.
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
]

EXPECTED_CONSTRAINTS = {
    "trades_cost_basis_broker_values",
    "trades_broker_source_and_broker_together",
}


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / "backend" / ".env")
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit(
            "DATABASE_URL is not set. This check needs a real Postgres; "
            "SQLite cannot tell numeric from double precision."
        )
    return url


def _column_types(cur) -> dict[str, str]:
    cur.execute(
        "select column_name, data_type from information_schema.columns "
        "where table_name = 'trades'"
    )
    return dict(cur.fetchall())


def _constraint_names(cur) -> set[str]:
    cur.execute(
        "select conname from pg_constraint "
        "where conrelid = 'trades'::regclass and contype = 'c'"
    )
    return {row[0] for row in cur.fetchall()}


def _refuses(cur, sql: str, params: tuple) -> bool:
    """True when Postgres rejects the insert. Uses a savepoint.

    Without one, the failed statement aborts the whole transaction and every
    later check reports "current transaction is aborted" -- which reads like
    the migration broke rather than the constraint working.
    """
    import psycopg2

    cur.execute("savepoint probe")
    try:
        cur.execute(sql, params)
    except psycopg2.errors.CheckViolation:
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
                    cur.execute(
                        (MIGRATIONS / filename).read_text(encoding="utf-8")
                    )

            # Production has five 'broker_gl' rows for the backfill to find;
            # this container has none, so the backfill would run against
            # nothing and the one line that matters would go unexercised --
            # including the ordering it depends on (D7: the pairing
            # constraint must come after it, or it is violated by these very
            # rows). One is planted here, inside the transaction.
            cur.execute("select id from lots limit 1")
            lot_row = cur.fetchone()
            planted = None
            if lot_row is not None:
                cur.execute(
                    "insert into trades (lot_id, action, shares, price, "
                    "trade_date, cost_basis_per_share, cost_basis_source) "
                    "values (%s, 'sell', 1, 1, current_date, 63.84, 'broker_gl') "
                    "returning id",
                    (lot_row[0],),
                )
                planted = cur.fetchone()[0]

            before = _column_types(cur)
            cur.execute(sql)

            if planted is not None:
                cur.execute(
                    "select cost_basis_broker from trades where id = %s", (planted,)
                )
                got = cur.fetchone()[0]
                print(f"  planted broker_gl row backfilled to: {got!r}")
                if got != "etrade":
                    failures.append(
                        f"the backfill left a pre-existing broker_gl row at "
                        f"{got!r}; every such row predates the column and "
                        "must be attributed"
                    )
            after = _column_types(cur)

            for column in (
                "cost_basis_broker",
                "realized_short_term_broker",
                "realized_long_term_broker",
            ):
                if column not in after:
                    failures.append(f"{column} was not added")

            for column in ("realized_short_term_broker", "realized_long_term_broker"):
                actual = after.get(column)
                if actual != "numeric":
                    failures.append(f"{column} is {actual}, expected numeric")

            # The neighbours, read from the live catalogue rather than
            # trusted from a comment. This is the check 0004 skipped.
            for neighbour in ("shares", "price", "fees", "cost_basis_per_share"):
                kind = before.get(neighbour)
                print(f"  trades.{neighbour:<22} {kind}")
                if neighbour != "cost_basis_per_share" and kind != "numeric":
                    failures.append(
                        f"trades.{neighbour} is {kind}; the assumption that "
                        "every money column here is numeric no longer holds"
                    )

            missing = EXPECTED_CONSTRAINTS - _constraint_names(cur)
            if missing:
                failures.append(f"constraints missing under these names: {missing}")

            cur.execute(
                "select count(*) from trades "
                "where cost_basis_source = 'broker_gl' and cost_basis_broker is null"
            )
            orphans = cur.fetchone()[0]
            print(f"  broker_gl rows with no broker after backfill: {orphans}")
            if orphans:
                failures.append(
                    f"{orphans} broker_gl rows still have no broker; the "
                    "backfill's assumption about this database is wrong"
                )

            cur.execute("select count(*) from trades where cost_basis_broker is not null")
            print(f"  rows backfilled to a broker: {cur.fetchone()[0]}")

            # The pairing constraint, on the engine that will actually
            # enforce it. Postgres and SQLite differ over NULL in CHECK.
            cur.execute("select id from lots limit 1")
            row = cur.fetchone()
            if row is None:
                print("  (no lots in this database; skipping the insert probes)")
            else:
                lot_id = row[0]
                insert = (
                    "insert into trades (lot_id, action, shares, price, trade_date, "
                    "cost_basis_per_share, cost_basis_source, cost_basis_broker) "
                    "values (%s, 'sell', 1, 1, current_date, %s, %s, %s)"
                )
                probes = [
                    ("broker_gl with no broker", (lot_id, 1.0, "broker_gl", None), True),
                    ("replayed with a broker", (lot_id, 1.0, "replayed", "chase"), True),
                    ("no source at all, with a broker", (lot_id, None, None, "chase"), True),
                    ("broker_gl with a broker", (lot_id, 1.0, "broker_gl", "chase"), False),
                    ("replayed with no broker", (lot_id, 1.0, "replayed", None), False),
                ]
                for label, params, should_refuse in probes:
                    refused = _refuses(cur, insert, params)
                    mark = "refused" if refused else "accepted"
                    print(f"  {label:<34} {mark}")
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
    print("\n0009 executed against a real Postgres and rolled back; all checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Run migration 0013 against a real Postgres, inspect it, then roll back.

Reading a migration does not tell you whether it runs. This repository has
shipped a file whose multi-line strings concatenated wrongly -- invisible on
the page, fatal on execution.

Asserted inside the transaction and before rolling back:

  * both indexes exist afterwards, under the names this script and the
    migration agree on (`scripts/tests/test_verify_migration_0013.py`
    pins that agreement -- a verifier looking for a name the migration
    never creates reports a healthy database that has no index)
  * each one covers what it is for: the ledger's declared ordering
    (`trade_date desc, created_at desc`) and the join to `lots`
  * the planner will actually use the ordering index -- an index Postgres
    declines to use is an index that changed nothing
  * no row of `trades` moved: same count, same summed shares

Run:  cd backend && uv run python ../scripts/verify_migration_0013.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "0013_add_trades_indexes.sql"

# The names this script looks for. Kept as a module constant so a test can
# compare it against the names the migration actually creates -- the two are
# one fact written twice, and this repo has shipped a guard that grew on
# only one of two implementations before.
EXPECTED_INDEXES = {
    "idx_trades_trade_date_created_at": ("trade_date", "created_at"),
    "idx_trades_lot_id": ("lot_id",),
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
            "SQLite has neither these index semantics nor a planner to ask."
        )
    return url


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import psycopg2

    sql = MIGRATION.read_text(encoding="utf-8")
    conn = psycopg2.connect(_database_url())
    conn.autocommit = False
    failures: list[str] = []
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*), coalesce(sum(shares), 0) from trades")
            rows_before, shares_before = cur.fetchone()
            print(f"  trades before: {rows_before} rows")

            cur.execute(sql)

            cur.execute(
                "select indexname, indexdef from pg_indexes "
                "where tablename = 'trades' order by indexname"
            )
            found = dict(cur.fetchall())
            for name, columns in EXPECTED_INDEXES.items():
                definition = found.get(name)
                if definition is None:
                    failures.append(f"{name} missing; found {sorted(found)}")
                    continue
                print(f"  {name}: {definition}")
                for column in columns:
                    if column not in definition:
                        failures.append(f"{name} does not cover {column}")

            # An index the planner declines to use changed nothing. Asked
            # with enable_seqscan off so a tiny table does not answer "seq
            # scan" for reasons that have nothing to do with the index.
            cur.execute("set local enable_seqscan = off")
            cur.execute(
                "explain select id from trades "
                "order by trade_date desc, created_at desc limit 50"
            )
            plan = " ".join(r[0] for r in cur.fetchall())
            uses_index = "idx_trades_trade_date_created_at" in plan
            print(f"  planner uses the ordering index: {uses_index}")
            if not uses_index:
                failures.append(f"planner ignored the ordering index; plan was: {plan}")

            cur.execute("select count(*), coalesce(sum(shares), 0) from trades")
            rows_after, shares_after = cur.fetchone()
            if (rows_after, shares_after) != (rows_before, shares_before):
                failures.append("creating an index changed trade data")
            else:
                print("  trades unchanged: same count, same summed shares")
    finally:
        conn.rollback()
        conn.close()
        print("  rolled back -- the database is as it was found")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\n0013 runs: both indexes exist and the planner uses the ordering one.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

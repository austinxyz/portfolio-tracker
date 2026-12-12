-- annual-flows-reconcile: how the shares arrived, where `action` cannot say.
--
-- WHY. trades.action has only buy and sell, so an RSU vest and a cash
-- purchase are the same row shape. Anything that sums buys as "money I put
-- in" overstates by the vested amount -- on production data one year's
-- vesting was a sizeable fraction of the buy total, and correcting it moved
-- the year's net contribution WITHOUT CHANGING ITS SIGN, so nothing on
-- screen would have revealed it.
--
-- The four rows this backfills already say `RSU vest 1/4` .. `4/4` in their
-- `note`. That is where the fact has been living, and it is not enough: note
-- is free text and `ilike '%rsu%'` is a predicate that drifts. The annual
-- card is about to consume this distinction, so it needs a column.
--
-- NULL MEANS CASH, not "unknown". Cash is the overwhelming default, and a
-- tri-state would put a third case in front of every reader for the sake of
-- rows nobody has.
--
-- ONE VALUE IN THE ENUM. espp and sell_to_cover are deliberately absent: a
-- value with no instances behind it reads as a case somebody handled, and
-- nobody has. The owner confirmed 2026-08-26 that the five EBAY sales
-- include no sell-to-cover.
--
-- NO BACKFILL HERE. The four rows are written by
-- scripts/backfill_trade_kind.py, which prints its reconciliation BEFORE it
-- commits and is dry-run by default. A migration cannot be dry-run, and this
-- repository has already shipped a script whose receipt printed after the
-- write -- by which point a wrong row was in the table.

alter table trades
  add column kind text;

-- Named explicitly, and the name must match models.py's __table_args__
-- character for character. An inline `check (...)` is auto-named by Postgres,
-- which is the drift 0005 shipped: nothing notices until a later migration
-- tries to drop it by name and fails in production only.
--
-- WHAT THIS ACTUALLY ENFORCES is the value set, and nothing else. The
-- `kind is null or` half is inert: a CHECK rejects only false, and with kind
-- NULL the bare `kind in ('rsu_vest')` evaluates to NULL, which is ACCEPTED.
-- A probe confirmed it -- removing that half left all three model tests
-- green. It is spelled out anyway, to say that NULL is intended-legal rather
-- than an accident of three-valued logic. 0009 used the bare form where the
-- right answer was the opposite and gave away half a constraint; the lesson
-- is to state the NULL branch explicitly, not to assume it is load-bearing.
alter table trades
  add constraint trades_kind_values
  check (kind is null or kind in ('rsu_vest'));

comment on column trades.kind is
  'How the shares arrived where action cannot say: rsu_vest, or NULL for cash. NULL is cash, not unknown.';

-- ORDER MATTERS, and the first version of this note said it did not.
--
-- RUN THIS BEFORE DEPLOYING THE BACKEND. models.py declares `kind`, so
-- SQLAlchemy puts it in every SELECT against trades -- and against a
-- database without the column that is `UndefinedColumn`, which is a 500 on
-- /api/trades, /api/portfolio/annual and the ticker page. Verified against
-- sqlite: `OperationalError: no such column: trades.kind`.
--
-- 0012 was the same mistake in the other direction: it dropped a column
-- BEFORE the code that declared it went away. Adding versus dropping is not
-- what makes it safe or unsafe -- what matters is whether the model and the
-- schema ever disagree, and "declares a column that is not there" and "does
-- not have a column the model declares" are the same disagreement.
--
-- The frontend MAY lead the backend: present() in reconcile.ts drops the
-- flows line when the response lacks the keys, rather than rendering NaN.
--
-- Rollback, and it needs the code to step back first for the same reason:
--   alter table trades drop constraint trades_kind_values;
--   alter table trades drop column kind;

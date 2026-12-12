-- broker-gl-readers: which broker a cost basis came from, and the broker's
-- own short/long split of the disposal.
--
-- THREE COLUMNS, TWO PURPOSES.
--
--   cost_basis_broker            WHO produced the figure. Orthogonal to
--                                cost_basis_source, which says WHICH KIND OF
--                                FILE it was read out of. Folding the two
--                                together would mean a new value in the
--                                source CHECK for every broker, and would
--                                change the meaning of the rows already
--                                carrying 'broker_gl'.
--
--   realized_*_term_broker       The broker's OWN split, in the broker's own
--                                terms. Storage for the per-disposal detail
--                                view; nothing computes with them today, and
--                                a test asserts that filling them in moves
--                                no figure on any screen.
--
-- WHY THE _broker SUFFIX IS NOT DECORATION. These are not this ledger's
-- numbers and they cannot be added to this ledger's numbers. Chase splits
-- its own proceeds against its own cost; this app uses its own price, share
-- count and fees, and the share counts do not even agree -- Chase reports
-- DIS at 40.9551 shares where this ledger replays to 40.6873. Without the
-- suffix, two figures sit side by side on a screen looking like they should
-- sum to a third, and they never will.
--
-- numeric, NOT double precision. Every money column on `trades` in
-- 0001_init.sql is numeric (shares, price, fees), and these get multiplied
-- and compared against stored costs. 0004 used double precision here and
-- its comment CLAIMED consistency with trades.price without anyone
-- checking; this one was checked by reading 0001.

alter table trades
  add column cost_basis_broker text,
  add column realized_short_term_broker numeric,
  add column realized_long_term_broker numeric;

-- Named explicitly, and the name must match models.py's __table_args__
-- character for character. An inline `check (...)` is auto-named by
-- Postgres, which is the drift 0005 shipped: nothing notices until a later
-- migration tries to drop it by name and fails in production only.
alter table trades
  add constraint trades_cost_basis_broker_values
  check (cost_basis_broker is null
         or cost_basis_broker in ('etrade','chase','fidelity'));

-- BACKFILL BEFORE THE PAIRING CONSTRAINT, not after. Adding it first fails
-- with "check constraint ... is violated by some row" -- the same way 0005
-- failed the first time it ran for real. Every existing 'broker_gl' row
-- predates this column and necessarily has no broker.
--
-- The value is not a guess, but it IS an assertion about the moment this
-- migration runs: that every 'broker_gl' row in the database came from
-- E*TRADE. That holds today (five rows, all EBAY, all from the E*TRADE G&L
-- statement) and it is why the Chase import must run AFTER this migration.
-- Running it before would get those rows relabelled 'etrade' here.
update trades
   set cost_basis_broker = 'etrade'
 where cost_basis_source = 'broker_gl'
   and cost_basis_broker is null;

-- Verification of the line above, to be run and eyeballed before the
-- constraint below is added. It must return 0. If it does not, some row
-- came from a broker this backfill does not know about, and guessing
-- 'etrade' for it would attribute one broker's tax document to another.
--
--   select count(*) from trades
--    where cost_basis_source = 'broker_gl' and cost_basis_broker is null;

-- The load-bearing one. It makes two states unrepresentable rather than
-- merely unlikely: "read off a broker statement, nobody knows whose", and
-- "attributed to a broker but not read off one".
--
-- coalesce, NOT a bare `cost_basis_source = 'broker_gl'`. With a NULL
-- source that comparison yields NULL, `NULL = true` is NULL, and a CHECK
-- ACCEPTS a NULL result -- so every buy (which has no source at all, since
-- 0005 pairs source with basis) could carry a broker's name, and that is
-- precisely one of the two states this constraint exists to forbid.
alter table trades
  add constraint trades_broker_source_and_broker_together
  check ((coalesce(cost_basis_source, '') = 'broker_gl')
         = (cost_basis_broker is not null));

comment on column trades.cost_basis_broker is
  'Which broker produced cost_basis_per_share, when cost_basis_source is '
  '''broker_gl''. NULL exactly when the source is anything else. Kept apart '
  'from cost_basis_source, which records which kind of file the figure was '
  'read out of rather than who wrote it.';

comment on column trades.realized_short_term_broker is
  'The broker''s own short-term realised figure for this disposal, on the '
  'BROKER''S share count and cost -- not comparable with, and never to be '
  'added to, anything this ledger computes. NULL (never 0) when the broker '
  'gave no split: 0 would claim the broker reported no short-term gain on a '
  'disposal it did classify.';

comment on column trades.realized_long_term_broker is
  'The broker''s own long-term realised figure for this disposal. See '
  'realized_short_term_broker.';

-- Rollback. ORDER MATTERS: the constraints reference the columns, so they
-- come off first.
--
--   alter table trades drop constraint trades_broker_source_and_broker_together;
--   alter table trades drop constraint trades_cost_basis_broker_values;
--   alter table trades drop column realized_short_term_broker;
--   alter table trades drop column realized_long_term_broker;
--   alter table trades drop column cost_basis_broker;
--
-- Rolling back the Chase import itself is separate, and follows the line
-- already written in 0007:
--
--   update trades set cost_basis_per_share = null, cost_basis_source = null
--    where cost_basis_source = 'broker_gl' and cost_basis_broker = 'chase';
--
-- Run that one BEFORE dropping the columns, or there is nothing left to
-- identify those rows by.

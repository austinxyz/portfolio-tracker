-- realized-pnl: record the cost basis behind each sale.
--
-- record_trade holds the exact per-share cost at the moment of a sell
-- (lot.avg_cost) and has been discarding it, so "what did this sale make"
-- does not exist anywhere in the database. This column keeps it.
--
-- NULLABLE AND NOT BACKFILLED, both deliberate.
--
-- NULL is the representation of "this trade has no cost record". The 128
-- rows imported from markdown keep it: seven of the lots they belong to
-- have sells with no acquisition record anywhere, so there is no number to
-- backfill with. Writing 0 instead would be the precise fake this change
-- exists to prevent -- a cost basis of zero makes realised P&L equal the
-- entire proceeds, which renders as a large green gain with nothing
-- anywhere to flag it.
--
-- Buys keep NULL permanently: a buy's "cost basis" is its own price, and a
-- column that always equals another column eventually diverges from it.
--
-- numeric, matching trades.price, trades.shares, trades.fees and every
-- other monetary column in this schema. An earlier draft used double
-- precision and its comment claimed that matched the neighbours; it did
-- not. Floating point is the wrong storage for a number that will be
-- multiplied by a share count and compared against another stored cost.
--
-- The CHECK mirrors `check (price > 0)` on the columns beside it, phrased
-- to allow NULL. It is defence in depth rather than the primary guard:
-- the service layer refuses a non-positive or non-finite value first, so
-- an API caller gets a 400 naming the parameter instead of a database
-- error it cannot act on. The constraint is what covers the OTHER path --
-- scripts/migrate_from_markdown.py writes lots and trades directly,
-- bypassing the service, and that is precisely how twelve lots with
-- avg_cost = 0 got into this database in the first place.

alter table trades
  add column cost_basis_per_share numeric
  check (cost_basis_per_share is null or cost_basis_per_share > 0);

comment on column trades.cost_basis_per_share is
  'Per-share acquisition cost at the moment of this sale. NULL on buys, and '
  'on sells recorded before this column existed. NULL means "no cost record", '
  'never "zero cost".';

-- realized-pnl-backfill: record where each cost basis came from.
--
-- After the backfill this column holds figures of four different
-- reliabilities at once:
--
--   recorded  captured by record_trade as the sale happened -- the only
--             one observed rather than derived
--   replayed  computed forward from the ledger; reproducible from this
--             database alone
--   unwound   solved backwards from today's avg_cost -- AN ESTIMATE, and
--             not a clean one: today's avg_cost comes from the broker,
--             who accounts FIFO, while this app averages. Un-winding a
--             FIFO number with average-cost arithmetic yields a value
--             that answers a question nobody asked. The owner chose it
--             knowingly; this marker is what keeps it findable.
--   imported  taken from positions.md, so it is the BROKER'S figure and
--             therefore FIFO, not this app's average cost. The backfilled
--             column is a mixed basis and this value is what makes that
--             visible instead of silent.
--
-- text with a CHECK rather than a Postgres enum: adding a value to an
-- enum needs a migration and locks, and this list will grow the first
-- time another source appears. Every other constrained column in this
-- schema (lots.status, trades.action, accounts.tax_type) is likewise a
-- plain column whose values SQLModel enforces -- the CHECK here is the
-- stricter option, chosen because scripts/ writes rows directly without
-- passing through the service, which is exactly how twelve lots with
-- avg_cost = 0 got in.
--
-- The second CHECK is the load-bearing one: the basis and its source live
-- and die together. Without it, "a cost basis whose origin is unknown"
-- becomes a representable state, and every reconciliation afterwards has
-- to decide what to do with it.

alter table trades
  add column cost_basis_source text;

-- Named explicitly so it matches the model's CheckConstraint. An inline
-- `check (...)` on the column is auto-named by Postgres
-- (trades_cost_basis_source_check) while the model calls it
-- trades_cost_basis_source_values -- a drift nothing would notice until a
-- later migration tried to drop it by name and failed only in production.
alter table trades
  add constraint trades_cost_basis_source_values
  check (cost_basis_source is null
         or cost_basis_source in ('recorded','replayed','unwound','imported'));

-- Order matters, and running this migration for real is what proved it:
-- adding the pairing constraint first fails with
--   "check constraint ... is violated by some row".
--
-- Any sale recorded between realized-pnl shipping and this migration has a
-- cost basis and, necessarily, no source -- the column did not exist yet.
-- Their provenance is not a guess: record_trade wrote them at the moment of
-- the sale, which is exactly what 'recorded' means. This is not the kind of
-- backfill 0004 refused; that one would have invented a cost basis, this
-- one records an origin already known for certain.
update trades
   set cost_basis_source = 'recorded'
 where cost_basis_per_share is not null
   and cost_basis_source is null;

alter table trades
  add constraint trades_cost_basis_and_source_together
  check ((cost_basis_per_share is null) = (cost_basis_source is null));

comment on column trades.cost_basis_source is
  'Where cost_basis_per_share came from: recorded (observed at sale time), '
  'replayed (computed from this ledger), unwound (estimated backwards -- see '
  'migration 0005), imported (the broker''s figure, FIFO basis). NULL exactly '
  'when cost_basis_per_share is NULL.';

-- Rollback for the backfill itself, kept here and in the script docstring
-- because there is deliberately no --undo flag: that would be a code path
-- nobody runs until the day it matters.
--
--   update trades set cost_basis_per_share = null, cost_basis_source = null
--   where cost_basis_source in ('replayed','unwound','imported');
--
-- It cannot touch 'recorded' rows, which are the only ones observed as
-- they happened.

-- acquisition-cost-import: where a lot's avg_cost came from, and when it was
-- last checked.
--
-- WHY. On 2026-08-17 thirty-three lots had their avg_cost corrected by hand
-- to the brokers' figures. In the database those values are indistinguishable
-- from the ones migrate_from_markdown transcribed out of positions.md years
-- earlier -- same column, same type, nothing recording that anybody checked
-- them. trades.cost_basis_per_share has had cost_basis_source beside it since
-- 0005 for exactly this reason; the comment there says it outright: without
-- it "a cost basis whose origin is unknown" is a representable state, and
-- every reconciliation afterwards has to decide what to do with it.
--
-- FOUR VALUES, AND WHY computed_holdings IS NOT broker_sheet.
--
--   markdown           transcribed out of positions.md. Neither an
--                      acquisition cost nor a year-start mark -- a value
--                      frozen at whatever the markdown said.
--   broker_sheet       read off the broker's own screen into the
--                      reconciliation sheet.
--   computed_holdings  computed from a holdings export. DELIBERATELY not
--                      equal to what the broker's screen says: the broker's
--                      Est. Cost Basis column is recomputed from tax status
--                      and moves on its own (EBAY: $7,242 on 2026-10-31 with
--                      no transaction behind it). Re-checking one means
--                      re-downloading a file and running a script; re-checking
--                      the other means looking at a screen. Folding them
--                      together would invite verifying the second against a
--                      figure it was never meant to match.
--   recorded           this ledger's own weighted average, maintained by
--                      record_trade.
--
-- ORDER MATTERS: add columns, BACKFILL, then add the constraints. Adding the
-- pairing constraint first fails with "check constraint ... is violated by
-- some row" -- the way 0005 failed the first time it ran for real.

alter table lots
  add column avg_cost_source text,
  add column avg_cost_as_of date;

-- Every existing row, including the thirty-three corrected by hand. The
-- migration does NOT try to guess which ones those were: it has no way to
-- verify such a guess, and guessing by status would mislabel the one lot
-- whose figure is computed rather than read off a screen. The labels are
-- written by the run that actually does the work.
update lots
   set avg_cost_source = 'markdown'
 where avg_cost is not null
   and avg_cost_source is null;

-- Named explicitly, and the names must match models.py's __table_args__
-- character for character. An inline `check (...)` is auto-named by Postgres,
-- which is the drift 0005 shipped: nothing notices until a later migration
-- tries to drop it by name and fails in production only.
alter table lots
  add constraint lots_avg_cost_and_source_together
  check ((avg_cost is null) = (avg_cost_source is null));

alter table lots
  add constraint lots_avg_cost_source_values
  check (avg_cost_source is null
         or avg_cost_source in ('markdown','broker_sheet','computed_holdings','recorded'));

-- coalesce, NOT a bare comparison. With a NULL source the bare form evaluates
-- to NULL, `NULL = false` is NULL, and a CHECK ACCEPTS a NULL result -- so a
-- row with no source at all could carry a checked-on date. 0009 gave away
-- half a constraint in exactly this way, and only one of the six model-level
-- tests can tell the two spellings apart.
alter table lots
  add constraint lots_avg_cost_as_of_only_when_checked
  check ((coalesce(avg_cost_source, '') in ('broker_sheet','computed_holdings'))
         = (avg_cost_as_of is not null));

comment on column lots.avg_cost_source is
  'Where avg_cost came from: markdown | broker_sheet | computed_holdings | recorded. Paired with the value by a CHECK.';
comment on column lots.avg_cost_as_of is
  'The day this row was last checked against an outside source -- NOT the day the broker observed the figure.';

-- Rollback:
--   alter table lots drop constraint lots_avg_cost_as_of_only_when_checked;
--   alter table lots drop constraint lots_avg_cost_source_values;
--   alter table lots drop constraint lots_avg_cost_and_source_together;
--   alter table lots drop column avg_cost_as_of, drop column avg_cost_source;

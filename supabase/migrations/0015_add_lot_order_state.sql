-- Whether each stop/target level is actually resting at the broker.
--
-- The levels have been storable since 0001 and shown on the positions page
-- for as long, but a level has never said whether it is a real order or
-- only a plan. Those two mean opposite things when the price arrives: a
-- live stop has already taken the owner out, a planned one is a thing they
-- must act on. One number column cannot hold that difference, so the page
-- renders a call to action and a notification as the same sentence.
--
-- THREE STATES, NOT A BOOLEAN. scripts/migrate_from_markdown.py writes
-- levels with no order information whatsoever; recording that as 'planned'
-- would assert something nobody said, and the page would show the
-- assertion as fact. 'unknown' is the honest value and the default for
-- every row that already has a level.
--
-- PER LEVEL, NOT PER ROW. A one-cancels-other pair commonly rests its
-- upper leg at target2 while target1 is only a plan, so "will this one
-- execute by itself" is a question about a level, not about the row.
--
-- Constraint names are spelled out. 0005 shipped an auto-named constraint
-- that drifted from the model's name, and nothing noticed until a later
-- migration tried to drop it by name and failed in production only.

alter table lots add column if not exists stop_order    text;
alter table lots add column if not exists target1_order text;
alter table lots add column if not exists target2_order text;

-- One per lot: the source carries one order statement per row. A date
-- rather than a flag because an order placed months ago may have filled or
-- lapsed without the source knowing -- the same reason price_as_of sits
-- beside price.
alter table lots add column if not exists order_as_of date;

-- Backfill before the pairing constraints go on, or every existing row
-- with a level violates them. 'unknown' is correct for all of them: no
-- order information has ever been recorded for any level in this table.
update lots set stop_order    = 'unknown' where stop    is not null and stop_order    is null;
update lots set target1_order = 'unknown' where target1 is not null and target1_order is null;
update lots set target2_order = 'unknown' where target2 is not null and target2_order is null;

-- `is null` on BOTH sides. Neither side can evaluate to NULL, so the CHECK
-- really does reject. The trap is comparing VALUES: `(a = 'x') = (b is not
-- null)` is NULL when `a` is NULL, and a CHECK ACCEPTS a NULL result --
-- 0009 gave away half a constraint exactly that way.
alter table lots add constraint lots_stop_and_order_together
  check ((stop is null) = (stop_order is null));
alter table lots add constraint lots_target1_and_order_together
  check ((target1 is null) = (target1_order is null));
alter table lots add constraint lots_target2_and_order_together
  check ((target2 is null) = (target2_order is null));

alter table lots add constraint lots_stop_order_values
  check (stop_order is null or stop_order in ('live','planned','unknown'));
alter table lots add constraint lots_target1_order_values
  check (target1_order is null or target1_order in ('live','planned','unknown'));
alter table lots add constraint lots_target2_order_values
  check (target2_order is null or target2_order in ('live','planned','unknown'));

-- DEPLOY ORDER: this migration must run BEFORE the backend that declares
-- these columns. The model puts every declared column into each SELECT
-- lots, so a backend ahead of the schema answers UndefinedColumn on every
-- request that touches a position. The question is never "is this an add
-- or a drop" -- it is "is there a version of the code that would SELECT a
-- column that does not exist at that moment". Here there is.

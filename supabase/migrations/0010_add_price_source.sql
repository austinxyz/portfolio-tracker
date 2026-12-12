-- price-history-backfill: where a stored price came from.
--
-- The table now holds two kinds of figure and nothing in the row said which:
--
--   history   a close read off a date-indexed bar. The date belongs to the
--             bar, so it is the day the market actually closed.
--   manual    whatever a caller handed to record_prices.
--
-- Before this column the fetch stored a live last-trade price filed under
-- the run date. A day later that is indistinguishable from a close, which
-- is how the table ended up with three dates three days apart and no way to
-- tell what any of them meant.
--
-- NULL IS A REAL STATE, NOT A GAP TO BE FILLED. Two kinds of row have no
-- knowable provenance:
--
--   * every row written before this migration
--   * rows for tickers no longer held -- the refresh fetches only tickers on
--     active lots, so a cleared position's rows are never revisited and will
--     keep their NULL forever
--
-- Hence no backfill below, and no 'unknown' sentinel: a sentinel would claim
-- someone determined the provenance and found it unknowable, when in fact
-- nobody looked. NULL says the honest thing.
--
-- text with a CHECK rather than a Postgres enum, matching cost_basis_source
-- in 0005: adding a value to an enum needs a migration and takes locks, and
-- this list will grow the first time another source appears.

alter table prices
  add column price_source text;

-- Named explicitly so it matches models.py's __table_args__ character for
-- character. An inline `check (...)` is auto-named by Postgres, which is the
-- drift 0005 shipped: nothing notices until a later migration tries to drop
-- it by name and fails in production only.
alter table prices
  add constraint prices_price_source_values
  check (price_source is null or price_source in ('history','manual'));

comment on column prices.price_source is
  'How this price was obtained: ''history'' (close read off a date-indexed '
  'bar) or ''manual'' (handed in via record_prices). NULL means the origin '
  'is genuinely unknown -- rows predating the column, and rows for tickers '
  'no longer held, which the refresh never revisits.';

-- Verification, to be run and eyeballed after this migration:
--
--   select coalesce(price_source, '(null)') as src, count(*)
--     from prices group by 1;
--
-- Expected immediately after migrating: every row '(null)'. This migration
-- deliberately changes no data.
--
-- Rollback. ORDER MATTERS: the constraint references the column.
--
--   alter table prices drop constraint prices_price_source_values;
--   alter table prices drop column price_source;
--
-- The price DATA is not rolled back by the above and should not be: the
-- range fetch writes real closes, which are more accurate than the
-- last-trade values they replace.

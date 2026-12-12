-- ytd-return, discovered during deployment: let annual_baselines.source say
-- 'derived_close'.
--
-- Seventeen lots hold shares at the start of the year with no recorded
-- mark, across five accounts. The share count is derivable from the ledger;
-- only the price was missing, and the market has one.
--
-- A separate value from 'jan1_statement' rather than the same one. Those
-- twelve marks were copied off year-end statements; these come from a price
-- feed. Both are defensible and they are not the same thing, and `source`
-- exists so that stays answerable -- the check against the 2025 closes that
-- established the statement figures ARE market marks was only possible
-- because the two could be told apart.
--
-- drop then add under the SAME name. 0005 shipped an auto-named constraint
-- that drifted from the model and nothing noticed until a later migration
-- tried to drop it by name.

alter table annual_baselines
  drop constraint annual_baselines_source_values;

alter table annual_baselines
  add constraint annual_baselines_source_values
  check (source in ('jan1_statement','derived_close'));

-- Rollback, and the order matters for the same reason it did in 0007: the
-- rows have to go before the value is withdrawn from the CHECK, or the
-- narrowed constraint is violated by some row.
--
--   delete from annual_baselines where source = 'derived_close';
--   alter table annual_baselines drop constraint annual_baselines_source_values;
--   alter table annual_baselines add constraint annual_baselines_source_values
--     check (source in ('jan1_statement'));

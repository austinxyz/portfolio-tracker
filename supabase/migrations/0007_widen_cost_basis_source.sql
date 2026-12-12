-- ytd-return: let trades.cost_basis_source say 'broker_gl'.
--
-- Distinct from 'imported' on purpose. That one means a figure transcribed
-- out of positions.md by hand; this one means a figure read off the
-- broker's Gain & Loss statement. The column feeds a total labelled
-- taxable, and a transcription is not a tax document — when a
-- reconciliation fails later, which of the two a number came from is the
-- first useful question.
--
-- drop then add under the SAME name, rather than an inline check. 0005
-- shipped an auto-named constraint that drifted from the model's name, and
-- nothing notices until a later migration tries to drop it by name and
-- fails in production only. The name below must match models.py's
-- __table_args__ character for character.

alter table trades
  drop constraint trades_cost_basis_source_values;

alter table trades
  add constraint trades_cost_basis_source_values
  check (cost_basis_source is null
         or cost_basis_source in
            ('recorded','replayed','unwound','imported','broker_gl'));

comment on column trades.cost_basis_source is
  'Where cost_basis_per_share came from: recorded (observed at sale time), '
  'replayed (computed from this ledger), unwound (estimated backwards -- see '
  'migration 0005), imported (transcribed from positions.md, the broker''s '
  'figure on a FIFO basis), broker_gl (read off the broker''s Gain & Loss '
  'statement -- the tax document). NULL exactly when cost_basis_per_share '
  'is NULL.';

-- Rollback, and the ORDER is load-bearing. The pairing constraint added in
-- 0005 requires cost_basis_per_share and cost_basis_source to be NULL or
-- non-NULL together, so the rows must be cleared before the value is
-- withdrawn from the CHECK -- otherwise the narrowed constraint is
-- "violated by some row", which is exactly how 0005 failed the first time
-- it ran for real.
--
--   update trades set cost_basis_per_share = null, cost_basis_source = null
--    where cost_basis_source = 'broker_gl';
--   alter table trades drop constraint trades_cost_basis_source_values;
--   alter table trades add constraint trades_cost_basis_source_values
--     check (cost_basis_source is null
--            or cost_basis_source in ('recorded','replayed','unwound','imported'));
--
-- Then re-run backfill_cost_basis.py to put those sales back on 'replayed'.

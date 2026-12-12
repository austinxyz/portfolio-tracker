-- ytd-return: what each lot held, and at what price, on the first day of
-- the year.
--
-- Its own table rather than either of the two places it could have gone,
-- and in both cases the reason is that the value would be destroyed by
-- something with no idea it matters:
--
--   lots.opening_cost_per_share is the column acquisition-cost-import
--   exists to overwrite. Storing the reconciliation origin there hands it
--   to a future change that is specifically about replacing it.
--
--   prices is keyed (ticker, as_of_date) with no account dimension, so it
--   cannot express two accounts holding different share counts of the same
--   ticker -- and refresh_prices writes to it, so one mistyped date would
--   overwrite a year-start mark with an ordinary quote, leaving nothing
--   behind to notice.
--
-- price_per_share is a MARKET mark, not a cost. For the twelve lots seeded
-- from the Jan1 rows it currently equals lots.avg_cost, because those lots
-- were imported with the year-start statement value standing in for an
-- acquisition cost nobody had. Surviving that coincidence is the entire
-- reason this table exists.
--
-- numeric, not double precision: every monetary column in this schema is
-- numeric (see 0001_init.sql), and these values get multiplied by share
-- counts and compared against other stored figures. 0004 shipped a
-- double precision column with a comment claiming it matched its
-- neighbours; it did not.

create table annual_baselines (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    lot_id uuid not null references lots(id),
    as_of_date date not null,
    shares numeric not null,
    price_per_share numeric not null,
    source text not null,
    created_at timestamptz not null default now()
);

-- Every constraint below is named explicitly so it matches the model's
-- __table_args__ character for character. An inline check(...) is
-- auto-named by Postgres and drifts from the model silently -- 0005 hit
-- exactly that, and nothing notices until a later migration tries to drop
-- one by name and fails in production only.

-- Seeding twice must not append a second opinion of the same fact: a
-- duplicate would double that lot's contribution to every later sum, and
-- the sum would still look plausible.
alter table annual_baselines
  add constraint annual_baselines_lot_date unique (lot_id, as_of_date);

-- A baseline whose origin is unrecorded is the state this table was added
-- to remove; unconstrained free text lets it back in through a typo.
alter table annual_baselines
  add constraint annual_baselines_source_values
  check (source in ('jan1_statement'));

-- Zero shares is not "held nothing" -- a lot that held nothing gets no row
-- at all. Zero here, or a zero price, makes the whole year's value read as
-- gain: the same shape as the twelve avg_cost = 0 lots that set this
-- sequence of changes off.
alter table annual_baselines
  add constraint annual_baselines_shares_positive check (shares > 0);

alter table annual_baselines
  add constraint annual_baselines_price_positive check (price_per_share > 0);

comment on table annual_baselines is
  'Year-start mark per lot: shares held and market price per share on the '
  'first day of the year. Independent of lots.avg_cost and '
  'trades.cost_basis_per_share by design -- annual figures must not move '
  'when acquisition costs are imported. See ytd-return design.md D1.';

-- Rollback: drop table annual_baselines;
-- Safe at any time -- this migration adds no column to any existing table,
-- which is part of why a new table was chosen over widening lots.

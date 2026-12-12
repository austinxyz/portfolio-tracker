-- supabase/migrations/0002_prices.sql
--
-- One closing price per ticker per trading day.
--
-- No user_id: a closing price is public data, identical for every user, so
-- carrying one would store the same fact N times and let the copies drift.
--
-- No foreign key to lots(ticker): that column is not unique (the UNIQUE is on
-- user_id/ticker/account_id) so it cannot be an FK target, and a price should
-- be allowed to exist for a ticker nobody currently holds.
--
-- The composite primary key is what makes writes idempotent -- re-running a
-- fetch for the same day overwrites that row via ON CONFLICT rather than
-- appending a second one.

create table prices (
    ticker text not null,
    as_of_date date not null,
    price numeric not null check (price > 0),
    created_at timestamptz not null default now(),
    primary key (ticker, as_of_date)
);

-- Rollback: drop table prices;

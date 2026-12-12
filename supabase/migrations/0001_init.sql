-- supabase/migrations/0001_init.sql

create extension if not exists pgcrypto;

create type tax_type as enum ('tax_free', 'tax_deferred', 'taxable');
create type lot_status as enum ('active', 'closed');
create type trade_action as enum ('buy', 'sell');

create table accounts (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    name text not null,
    tax_type tax_type not null,
    created_at timestamptz not null default now(),
    unique (user_id, name)
);

create table lots (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    account_id uuid not null references accounts(id),
    ticker text not null,
    stock_type text,
    opening_shares numeric not null default 0,
    opening_date date,
    opening_cost_per_share numeric,
    current_shares numeric not null default 0,
    avg_cost numeric,
    status lot_status not null default 'active',
    stop numeric,
    target1 numeric,
    target2 numeric,
    notes text,
    created_at timestamptz not null default now(),
    unique (user_id, ticker, account_id)
);

create table trades (
    id uuid primary key default gen_random_uuid(),
    lot_id uuid not null references lots(id),
    action trade_action not null,
    shares numeric not null check (shares > 0),
    price numeric not null check (price > 0),
    fees numeric not null default 0,
    trade_date date not null,
    note text,
    created_at timestamptz not null default now()
);

create table daily_snapshots (
    id uuid primary key default gen_random_uuid(),
    user_id text not null,
    snapshot_date date not null,
    total_market_value numeric not null,
    total_cost_basis numeric not null,
    created_at timestamptz not null default now(),
    unique (user_id, snapshot_date)
);

-- 0013: give `trades` the indexes its own default ordering needs.
--
-- Until now this schema had no index at all beyond primary keys, which was
-- survivable only because nothing paginated: the ledger endpoint sorts the
-- whole table ONCE per request. Paging turns that into one sort per page,
-- so the index has to exist before paging is worth doing anywhere.
--
-- Adding an index constrains no deployment order: old code does not read it
-- and new code does not name it. (Dropping a column is the opposite -- 0012
-- did that and took production down for the length of a deploy.)
--
-- Rollback:
--   drop index if exists idx_trades_trade_date_created_at;
--   drop index if exists idx_trades_lot_id;

-- The ledger's declared order. `created_at` is in here because it is the
-- documented tiebreaker for trades on the same day -- an index on
-- trade_date alone still leaves that tiebreak to a sort.
create index if not exists idx_trades_trade_date_created_at
    on trades (trade_date desc, created_at desc);

-- Every ledger row resolves its ticker and account through `lots`, and the
-- foreign key does not create an index on the referencing side in Postgres.
create index if not exists idx_trades_lot_id
    on trades (lot_id);

-- buckets: which of the seven buckets each ticker belongs to, and the
-- removal of the column that was originally meant to hold it.
--
-- WHY A TABLE AND NOT A COLUMN ON lots. A bucket answers "what is this
-- money betting on", which is a property of the SECURITY, not of one
-- account's holding of it. Six tickers are held in two accounts each on
-- production (KWEB, TQQQ, VT, AVGO, MCHI, PLTR) and their bucket is
-- necessarily the same in both. A per-lot column makes "the same ticker in
-- two buckets" a representable state with nothing to stop it; keying on the
-- ticker makes it unwritable. Same reasoning as 0011's paired CHECKs: an
-- inconsistency that cannot be represented needs no test to catch it.
--
-- ASCII SLUGS, NOT THE DISPLAY NAMES. Every other CHECK-constrained column
-- in this schema is a slug (taxable, markdown, broker_sheet,
-- computed_holdings). This value also goes into a URL and into an MCP tool
-- argument, and one display name is 小盘/投机 -- a slash that would have to
-- be escaped for no gain. The Chinese names live in the frontend.
--
--   broad        宽基        blue_chip  蓝筹      thematic  赛道仓
--   speculative  小盘/投机   locked     锁定大仓  china     中国
--   leveraged    杠杆
--
-- NO 'other' VALUE, DELIBERATELY. A ticker with no row here is unclassified
-- and is shown as such; it does not join a bucket named 其他. The source
-- design (rwh-overlay portfolio-pnl-design §7) says why: a silent
-- catch-all costs more than a crash because nobody notices it.

create table ticker_buckets (
    ticker text primary key,
    bucket text not null
);

alter table ticker_buckets
  add constraint ticker_buckets_bucket_values
  check (bucket in ('broad','blue_chip','thematic','speculative',
                    'locked','china','leveraged'));

comment on table ticker_buckets is
  'ticker -> bucket. A dictionary, not a mirror of the holdings: a row may name a security nothing is held in yet, and it contributes to no total.';

-- DROPPING lots.stock_type. It has been NULL for every row since
-- 0001_init.sql created it, and the whole repository references it in
-- exactly two places: its declaration in models.py and the CREATE TABLE
-- above it. No writer, no reader, no test.
--
-- Dropped rather than left with a comment, because its NAME looks like it
-- should hold the bucket. The next person to read it would fill it in, and
-- that recreates precisely the per-lot inconsistency this table removes.
alter table lots drop column stock_type;

-- Rollback:
--   alter table lots add column stock_type text;   -- all values were NULL
--   drop table ticker_buckets;

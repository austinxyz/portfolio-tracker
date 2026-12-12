import enum
import uuid
from datetime import date, datetime
from typing import Optional

from sqlmodel import SQLModel, Field, UniqueConstraint
from sqlalchemy import CheckConstraint


class TaxType(str, enum.Enum):
    tax_free = "tax_free"
    tax_deferred = "tax_deferred"
    taxable = "taxable"


class LotStatus(str, enum.Enum):
    active = "active"
    closed = "closed"


class TradeAction(str, enum.Enum):
    buy = "buy"
    sell = "sell"


class Account(SQLModel, table=True):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: str
    name: str
    tax_type: TaxType
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Lot(SQLModel, table=True):
    __tablename__ = "lots"
    # Mirrored from 0011, and the names must match that file character for
    # character. 0005 shipped an auto-named constraint that drifted from the
    # model's name, and nothing noticed until a later migration tried to drop
    # it by name and failed in production only.
    __table_args__ = (
        UniqueConstraint("user_id", "ticker", "account_id"),
        # The load-bearing one. Without it "a cost basis whose origin is
        # unknown" is a representable state -- which is exactly the state
        # thirty-three lots were left in when they were corrected by hand on
        # 2026-08-17, indistinguishable from the values transcribed out of
        # positions.md years earlier.
        CheckConstraint(
            "(avg_cost is null) = (avg_cost_source is null)",
            name="lots_avg_cost_and_source_together",
        ),
        CheckConstraint(
            "avg_cost_source is null or avg_cost_source in "
            "('markdown','broker_sheet','computed_holdings','recorded')",
            name="lots_avg_cost_source_values",
        ),
        # `computed_holdings` is kept apart from `broker_sheet` because the
        # two are re-checked differently: one is read off the broker's own
        # screen, the other is computed from a holdings export and is
        # DELIBERATELY not equal to what that screen says (the broker's
        # estimate column is recomputed from tax status). Folding them
        # together would invite someone to verify the second against a
        # figure it was never meant to match.
        #
        # coalesce, NOT a bare comparison: with a NULL source the bare form
        # evaluates to NULL, `NULL = true` is NULL, and a CHECK ACCEPTS a
        # NULL result -- so a row with no source at all could carry a
        # checked-on date. 0009 gave away half a constraint exactly this way.
        CheckConstraint(
            "(coalesce(avg_cost_source, '') in "
            "('broker_sheet','computed_holdings')) "
            "= (avg_cost_as_of is not null)",
            name="lots_avg_cost_as_of_only_when_checked",
        ),
        # A level and whether it is actually resting at the broker travel
        # together, for the same reason avg_cost travels with its source: a
        # level whose order state is unknowable is a representable state,
        # and it is the one the page cannot render honestly.
        #
        # `is null` on BOTH sides, so neither side can evaluate to NULL and
        # the CHECK really does reject. The trap is comparing VALUES --
        # `(a = 'x') = (b is not null)` is NULL when `a` is NULL, and a
        # CHECK accepts NULL. 0009 gave away half a constraint that way.
        CheckConstraint(
            "(stop is null) = (stop_order is null)",
            name="lots_stop_and_order_together",
        ),
        CheckConstraint(
            "(target1 is null) = (target1_order is null)",
            name="lots_target1_and_order_together",
        ),
        CheckConstraint(
            "(target2 is null) = (target2_order is null)",
            name="lots_target2_and_order_together",
        ),
        # Three states, not a boolean. `unknown` is load-bearing:
        # migrate_from_markdown writes levels with no order information at
        # all, and recording that as `planned` would assert something
        # nobody said -- a claim the page would then show as fact.
        CheckConstraint(
            "stop_order is null or stop_order in "
            "('live','planned','unknown')",
            name="lots_stop_order_values",
        ),
        CheckConstraint(
            "target1_order is null or target1_order in "
            "('live','planned','unknown')",
            name="lots_target1_order_values",
        ),
        CheckConstraint(
            "target2_order is null or target2_order in "
            "('live','planned','unknown')",
            name="lots_target2_order_values",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: str
    account_id: uuid.UUID = Field(foreign_key="accounts.id")
    ticker: str
    opening_shares: float = 0
    opening_date: Optional[date] = None
    opening_cost_per_share: Optional[float] = None
    current_shares: float = 0
    avg_cost: Optional[float] = None
    #: Where `avg_cost` came from. Paired with the value by a CHECK, so a
    #: figure with no stated origin cannot be stored at all.
    avg_cost_source: Optional[str] = None
    #: The day this row was last checked against an outside source -- NOT the
    #: day the broker observed the figure. It answers "how long since anyone
    #: checked this", which is the question actually asked.
    avg_cost_as_of: Optional[date] = None
    status: LotStatus = LotStatus.active
    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    #: Whether each level is actually resting at the broker.
    #:
    #: `live` (really placed), `planned` (decided but not placed), or
    #: `unknown` (nobody has said). Per LEVEL, not per row: a one-cancels-
    #: other pair commonly rests its upper leg at target2 while target1 is
    #: only a plan, and "will this one execute by itself" is a question
    #: about one level, not about the row.
    #:
    #: Paired with its level by a CHECK above.
    stop_order: Optional[str] = None
    target1_order: Optional[str] = None
    target2_order: Optional[str] = None
    #: The day this lot's order information last came from. One per lot --
    #: the source carries one statement per row -- and NOT paired with the
    #: three states above: the levels may each be absent while the date
    #: still describes when the information was gathered.
    #:
    #: A date rather than a flag because an order placed months ago may
    #: have filled or lapsed without anyone updating the source, which is
    #: the same reason `price_as_of` sits beside `price`.
    order_as_of: Optional[date] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class TickerBucket(SQLModel, table=True):
    """Which of the seven buckets a ticker belongs to.

    Keyed on the TICKER, not on the lot. A bucket answers "what is this
    money betting on", and that is a property of the security -- six
    tickers are held in two accounts each on production and their bucket
    is necessarily the same in both. A per-lot column would make "the same
    ticker in two buckets" representable with nothing to stop it; the
    primary key makes it unwritable.

    This is a dictionary, not a mirror of the holdings: a row may name a
    ticker nothing is held in yet, which is what "classify it before I buy
    it" looks like. Such a row contributes to no total.
    """

    __tablename__ = "ticker_buckets"
    # Mirrored from 0012, and the name must match that file character for
    # character. 0005 shipped an auto-named constraint that drifted from the
    # model's name, and nothing noticed until a later migration tried to
    # drop it by name and failed in production only.
    __table_args__ = (
        CheckConstraint(
            "bucket in ('broad','blue_chip','thematic','speculative',"
            "'locked','china','leveraged')",
            name="ticker_buckets_bucket_values",
        ),
    )

    ticker: str = Field(primary_key=True)
    #: One of seven. ASCII slugs rather than the display names: every other
    #: CHECK-constrained column in this schema is a slug, this value goes
    #: into a URL and an MCP argument, and one display name carries a slash.
    bucket: str


class Trade(SQLModel, table=True):
    __tablename__ = "trades"
    # Mirrored from 0005. Declared here as well as in the migration for the
    # same reason the UniqueConstraints above are: the tests build their
    # schema from these models, so a constraint that lived only in the SQL
    # file would be untested until it reached production.
    __table_args__ = (
        CheckConstraint(
            "cost_basis_source is null or cost_basis_source in "
            "('recorded','replayed','unwound','imported','broker_gl')",
            name="trades_cost_basis_source_values",
        ),
        # The load-bearing one. Without it "a cost basis whose origin is
        # unknown" is a representable state, and every reconciliation
        # afterwards has to decide what to do with it.
        CheckConstraint(
            "(cost_basis_per_share is null) = (cost_basis_source is null)",
            name="trades_cost_basis_and_source_together",
        ),
        # Mirrored from 0009. Names must match that file character for
        # character -- 0005 shipped an auto-named constraint that drifted
        # from the model's name, and nothing noticed until a later migration
        # tried to drop it by name and failed in production only.
        CheckConstraint(
            "cost_basis_broker is null or cost_basis_broker in "
            "('etrade','chase','fidelity')",
            name="trades_cost_basis_broker_values",
        ),
        # The load-bearing one, and the reason source and broker are two
        # columns rather than more values in one enum. It makes both halves
        # unrepresentable: "read off a broker statement, nobody knows whose"
        # and "attributed to a broker but not read off one". A later
        # reconciliation meeting either has nothing to do but guess.
        # coalesce, NOT the bare `cost_basis_source = 'broker_gl'`. With a
        # NULL source that comparison is NULL rather than false, `NULL =
        # true` is NULL, and a CHECK ACCEPTS a NULL result -- so every buy
        # (which has no source at all, since 0005 pairs source with basis)
        # could carry a broker's name. That is one of the two states this
        # constraint exists to forbid, given away by three-valued logic.
        CheckConstraint(
            "(coalesce(cost_basis_source, '') = 'broker_gl') "
            "= (cost_basis_broker is not null)",
            name="trades_broker_source_and_broker_together",
        ),
        # Mirrored from 0014. The ONLY thing this enforces is the value set:
        # a probe that widened it left every test green except the one that
        # feeds it an unknown kind.
        #
        # The `kind is null or` half enforces NOTHING, and saying so here is
        # the point. A CHECK rejects only false; with kind NULL the bare
        # `kind in (...)` evaluates to NULL, and NULL is ACCEPTED -- so both
        # spellings admit a cash row. It is written out anyway, as a
        # statement that NULL is intended-legal rather than an accident of
        # three-valued logic, because the next person to touch this column
        # would otherwise have to re-derive that. 0009 shipped the bare form
        # where the right answer was the opposite and gave away half a
        # constraint; the lesson is to state the NULL branch, not to believe
        # it is always doing work.
        CheckConstraint(
            "kind is null or kind in ('rsu_vest')",
            name="trades_kind_values",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    lot_id: uuid.UUID = Field(foreign_key="lots.id")
    action: TradeAction
    shares: float
    price: float
    fees: float = 0
    trade_date: date
    note: Optional[str] = None
    # Per-share acquisition cost at the moment of this sale, captured from
    # lot.avg_cost by record_trade. NULL on buys -- a buy's cost basis is
    # its own price -- and NULL on sells recorded before this column
    # existed. NULL means "no cost record", never "zero cost": a zero here
    # would make realised P&L equal the whole proceeds and render as a
    # large green gain with nothing to flag it.
    cost_basis_per_share: Optional[float] = None
    # Where that figure came from: 'recorded' (observed at sale time),
    # 'broker_gl' (read off the broker's Gain & Loss statement -- the tax
    # document, kept distinct from 'imported' below, which is a hand
    # transcription out of positions.md; this column feeds a total labelled
    # taxable and the difference is the first thing worth knowing when one
    # fails to reconcile),
    # 'replayed' (computed from this ledger), 'unwound' (estimated
    # backwards -- see migration 0005), 'imported' (the broker's figure,
    # which is FIFO rather than this app's average cost). NULL exactly
    # when cost_basis_per_share is NULL; the database enforces that pair,
    # because a cost basis whose origin is unknown is a state every later
    # reconciliation would have to decide what to do with.
    cost_basis_source: Optional[str] = None
    # WHO produced that figure, where the source is a broker statement.
    # Separate from cost_basis_source, which says which KIND of file it was
    # read out of: folding the two together would mean a new value in the
    # source CHECK for every broker, and would change what the rows already
    # carrying 'broker_gl' mean. NULL exactly when the source is not
    # 'broker_gl'; the database enforces that pair.
    cost_basis_broker: Optional[str] = None
    # The broker's OWN short/long split for this disposal, in its own terms.
    # Deliberately not comparable with anything this app computes: the
    # broker splits its own proceeds and its own cost, and the share counts
    # do not even agree (Chase has DIS at 40.9551 shares where this ledger
    # replays to 40.6873). The _broker suffix is there so nothing on a
    # screen ever looks like it should add up with a figure beside it.
    #
    # NULL, never 0, when the broker gave no split -- Fidelity gives none at
    # all, and E*TRADE has no such column. 0 is a different claim: it says
    # the broker reported nothing short-term on a disposal it did classify.
    realized_short_term_broker: Optional[float] = None
    realized_long_term_broker: Optional[float] = None
    # How the shares arrived, where that is not what `action` already says.
    # NULL means cash -- not "unknown". Cash is the overwhelming default,
    # and a tri-state would put a third thing in front of every reader for
    # the sake of rows nobody has.
    #
    # This exists because `action` cannot tell an RSU vest from a cash buy:
    # a block of vested shares arrives without costing anything, and any sum
    # of buys called "money I put in" is too high by their whole market
    # value. The four rows already say `RSU vest 1/4` .. `4/4` in `note` --
    # but note is free text, and `ilike '%rsu%'` is a predicate that drifts.
    # A figure the interface consumes needs a column it can trust.
    kind: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Price(SQLModel, table=True):
    """One closing price per ticker per trading day.

    No user_id: a closing price is public data, identical for every user.
    Carrying one would store the same fact N times and let the copies drift.
    No foreign key to lots.ticker either -- that column is not unique
    (UNIQUE is on user_id/ticker/account_id), so it cannot be an FK target,
    and a price should be allowed to exist for a ticker nobody currently holds.

    The composite primary key is what makes writes idempotent: re-running a
    fetch for the same day overwrites that row instead of appending.
    """

    __tablename__ = "prices"
    # Mirrored from 0011. The name must match that file character for
    # character -- 0005 shipped a constraint whose name drifted from the
    # model's, and nothing noticed until a later migration tried to drop it
    # by name and failed in production only.
    __table_args__ = (
        CheckConstraint(
            "price_source is null or price_source in ('history','manual')",
            name="prices_price_source_values",
        ),
    )

    ticker: str = Field(primary_key=True)
    as_of_date: date = Field(primary_key=True)
    price: float
    # Where this figure came from. 'history' is a close read off a
    # date-indexed bar; 'manual' is a value a caller handed to
    # record_prices. Kept beside the price for the same reason
    # cost_basis_source is kept beside the cost basis: a number whose origin
    # is unknown makes every later reconciliation guess.
    #
    # NULL means genuinely unknown, and it is not a gap to be filled later.
    # Rows predating this column have no knowable provenance, and neither do
    # rows for tickers no longer held -- the refresh only fetches tickers on
    # active lots, so a cleared position's rows are never revisited. There
    # is no honest value to put in them, so the column stays nullable.
    price_source: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AnnualBaseline(SQLModel, table=True):
    """What a lot held, and at what price, on the first day of the year.

    Its own table rather than the two places it could have gone, and the
    reason is the same in both cases -- the value would be destroyed by
    something that has no idea it matters:

      lots.opening_cost_per_share is the column acquisition-cost-import
      exists to overwrite. Storing the reconciliation origin there hands it
      to a future change that is specifically about replacing it.

      prices is keyed (ticker, as_of_date) with no account dimension, so it
      cannot express two accounts holding different share counts of the
      same ticker -- and refresh_prices writes to it, so one mistyped date
      would overwrite a year-start mark with a quote and leave nothing to
      notice.

    `price_per_share` is a MARKET mark, not a cost. For the twelve lots
    seeded from the Jan1 rows it happens to equal lots.avg_cost today,
    because those lots were imported with the year-start statement value
    standing in for an acquisition cost nobody had. That coincidence is
    what this table exists to survive.
    """

    __tablename__ = "annual_baselines"
    # Named to match 0006 exactly. An inline check(...) would be auto-named
    # by Postgres and drift from the model, which 0005 found the hard way --
    # nothing notices until a later migration drops it by name.
    __table_args__ = (
        UniqueConstraint("lot_id", "as_of_date", name="annual_baselines_lot_date"),
        CheckConstraint(
            "source in ('jan1_statement','derived_close')",
            name="annual_baselines_source_values",
        ),
        # Zero is not "held nothing" -- a lot that held nothing gets no row.
        # Zero here would make the whole year's value read as gain, which is
        # the same shape as the twelve avg_cost = 0 lots that started this
        # sequence of changes.
        CheckConstraint("shares > 0", name="annual_baselines_shares_positive"),
        CheckConstraint(
            "price_per_share > 0", name="annual_baselines_price_positive"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: str
    lot_id: uuid.UUID = Field(foreign_key="lots.id")
    as_of_date: date
    shares: float
    price_per_share: float
    source: str
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DailySnapshot(SQLModel, table=True):
    __tablename__ = "daily_snapshots"
    __table_args__ = (UniqueConstraint("user_id", "snapshot_date"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: str
    snapshot_date: date
    total_market_value: float
    total_cost_basis: float
    created_at: datetime = Field(default_factory=datetime.utcnow)

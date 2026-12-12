from dataclasses import dataclass, field
from datetime import date as date_cls
from typing import Optional

from sqlmodel import Session, select

from app.market_calendar import market_today
from app.models import DailySnapshot
from app.services.positions import list_positions
from app.services.prices import resolve_day_pair


@dataclass
class AccountDayChange:
    """One account's slice of the day, in the same terms as the portfolio's."""

    account: str
    day_change: float
    day_change_pct: Optional[float]


@dataclass
class PortfolioSummaryOut:
    total_market_value: float
    total_cost_basis: float
    total_unrealized_pnl: float
    # Count of positions excluded from total_market_value/total_unrealized_pnl
    # because get_price failed for them (see list_positions/_to_position_out).
    # A caller must check this before treating the totals as complete — a
    # nonzero count means the totals understate the true portfolio value,
    # not that the missing positions are worth zero.
    positions_missing_price: int
    # The day figures. All of these are empty rather than zero when the
    # price table holds fewer than two trading days -- there is nothing to
    # compare, and a zero would read as a flat market.
    #
    # `positions_up + positions_down` is deliberately allowed to be LESS
    # than `positions_with_day_data`: a position that did not move counts as
    # having data while counting toward neither direction. The two numbers
    # are not redundant and the disclosure line needs both.
    #
    # day_as_of / day_prev_as_of are carried so a caller can see WHICH two
    # days produced these figures. Positions and this summary are separate
    # requests; a refresh landing between them would otherwise make the
    # stamp and the table disagree with nothing on screen to show it.
    day_change: Optional[float] = None
    day_change_pct: Optional[float] = None
    positions_with_day_data: int = 0
    positions_up: int = 0
    positions_down: int = 0
    day_as_of: Optional[date_cls] = None
    day_prev_as_of: Optional[date_cls] = None
    accounts_day: list[AccountDayChange] = field(default_factory=list)


def get_portfolio_summary(
    session: Session, user_id: str, today: date_cls | None = None
) -> PortfolioSummaryOut:
    positions = list_positions(session, user_id=user_id)
    # market_value/unrealized_pnl are None when get_price failed for that
    # ticker (see PositionOut). Summing None directly raises TypeError, so
    # positions with a failed price lookup are excluded from the totals
    # entirely rather than treated as contributing 0 — the distinction is
    # tracked via positions_missing_price so callers aren't misled into
    # thinking an incomplete total is the whole portfolio.
    # Cost basis is excluded for the same set of positions too (not just
    # market_value/pnl) so total_unrealized_pnl stays reconcilable as
    # total_market_value - total_cost_basis instead of mixing a complete
    # cost basis against a partial market value.
    priced = [p for p in positions if p.market_value is not None]
    positions_missing_price = len(positions) - len(priced)
    total_market_value = sum(p.market_value for p in priced)
    total_cost_basis = sum(p.cost_basis for p in priced)
    total_pnl = sum(p.unrealized_pnl for p in priced)

    # `is not None`, never `or 0`: a position that held steady has a real 0
    # and belongs in the counts, while one with no comparable prior day has
    # None and must stay out of both the sum and the counts.
    comparable = [p for p in positions if p.day_change is not None]
    pair = resolve_day_pair(session)
    if comparable:
        day_change = sum(p.day_change for p in comparable)
        prior_value = sum(
            p.current_shares * p.prev_price for p in comparable
        )
        day_change_pct = (day_change / prior_value * 100) if prior_value else None
    else:
        day_change = None
        day_change_pct = None

    by_account: dict[str, list] = {}
    for p in comparable:
        by_account.setdefault(p.account, []).append(p)
    accounts_day = []
    for name, ps in sorted(by_account.items()):
        change = sum(p.day_change for p in ps)
        prior = sum(p.current_shares * p.prev_price for p in ps)
        accounts_day.append(
            AccountDayChange(
                account=name,
                day_change=change,
                day_change_pct=(change / prior * 100) if prior else None,
            )
        )

    # One "today" for both the label and the gate. Deriving them separately
    # lets a caller that passes an explicit `today` write a snapshot dated
    # one day while the decision to write it was made about another -- the
    # exact inconsistency market_today() exists to prevent.
    today_in_market = today or market_today()
    snapshot_date = today_in_market
    # Only write a snapshot when every position is priced AS OF TODAY.
    #
    # "Has a price" is no longer a strong enough test. Stale prices still
    # produce a market value, so positions_missing_price == 0 is true even
    # when the fetcher has been down for a week -- and every call would then
    # write the same totals under a new date, leaving a flat stretch of
    # history that cannot be told apart from a genuinely quiet market. A gap
    # in the series is the honest outcome.
    #
    # A missing price gives price_as_of None, which fails this check too, so
    # this one condition covers both the stale and the absent case.
    all_priced_today = all(p.price_as_of == today_in_market for p in positions)
    if all_priced_today:
        existing = session.exec(
            select(DailySnapshot).where(
                DailySnapshot.user_id == user_id, DailySnapshot.snapshot_date == snapshot_date
            )
        ).first()
        if existing:
            existing.total_market_value = total_market_value
            existing.total_cost_basis = total_cost_basis
            session.add(existing)
        else:
            session.add(DailySnapshot(
                user_id=user_id,
                snapshot_date=snapshot_date,
                total_market_value=total_market_value,
                total_cost_basis=total_cost_basis,
            ))
        session.commit()

    return PortfolioSummaryOut(
        total_market_value=total_market_value,
        total_cost_basis=total_cost_basis,
        total_unrealized_pnl=total_pnl,
        positions_missing_price=positions_missing_price,
        day_change=day_change,
        day_change_pct=day_change_pct,
        positions_with_day_data=len(comparable),
        positions_up=sum(1 for p in comparable if p.day_change > 0),
        positions_down=sum(1 for p in comparable if p.day_change < 0),
        day_as_of=pair[0] if pair and comparable else None,
        day_prev_as_of=pair[1] if pair and comparable else None,
        accounts_day=accounts_day,
    )

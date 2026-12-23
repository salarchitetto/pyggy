"""Plain data for the This month tab."""

from __future__ import annotations

import calendar
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from finance_core.budget import category_pace
from finance_core.forecast import Event, checking_forecast, daily_spending, recurring_flows
from finance_core.models import Account, AccountType, BalanceSnapshot, Transaction, TxnKind
from finance_core.month_ahead import (
    PaceBreakdown,
    balance_by_day,
    card_payment_bills,
    pace_breakdown,
    paycheck_flows,
)
from finance_core.networth import latest_snapshots
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.finances import FinancesView

ZERO = Decimal(0)


@dataclass(frozen=True)
class ThisMonthView:
    today: date
    finances: FinancesView
    cumulative: tuple[Decimal, ...]  # spent by day
    category_pace: Mapping[str, Decimal]
    checking_balance: Decimal
    events: tuple[Event, ...]
    breakdown: PaceBreakdown | None = None
    balances: tuple[Decimal, ...] = ()  # checking at the end of each day, today first
    checking_names: tuple[str, ...] = ()

    @property
    def projected(self) -> Decimal:
        """The month's projected total, as "How the pace is worked out" shows it."""
        return self.breakdown.projected if self.breakdown else self.finances.pace.projected

    @property
    def over_by(self) -> Decimal:
        """Positive: projected over budget by this much."""
        return self.projected - self.finances.budget

    @property
    def lowest(self) -> tuple[date, Decimal]:
        """The lowest checking balance ahead and the day it's reached (today if nothing
        takes it lower)."""
        low = (self.today, self.checking_balance)
        for e in self.events:
            if e.balance_after < low[1]:
                low = (e.day, e.balance_after)
        return low

    @property
    def days_left(self) -> int:
        return self.finances.pace.days_left

    @property
    def per_day(self) -> Decimal | None:
        left = self.finances.budget - self.finances.spent
        return left / self.days_left if self.days_left > 0 else None


def build_this_month(
    *,
    finances: FinancesView,
    posted: Sequence[Transaction],
    accounts: Sequence[Account],
    balances: Sequence[BalanceSnapshot],
    now_balances_at: object,
) -> ThisMonthView:
    today = finances.today
    by_id = {a.id: a for a in accounts}
    checking = [a for a in accounts if a.type is AccountType.CHECKING and not a.archived]
    latest = latest_snapshots(balances, now_balances_at)  # type: ignore[arg-type]
    start = sum((latest[a.id].current for a in checking if a.id in latest), ZERO)
    horizon = today + timedelta(days=30)
    income = recurring_flows(posted, by_id, TxnKind.INCOME, today, horizon)
    income = income or paycheck_flows(posted, by_id, today, horizon)
    investing = recurring_flows(posted, by_id, TxnKind.INVESTMENT_CONTRIBUTION, today, horizon)
    owed = {
        a.id: latest[a.id].current
        for a in accounts
        if a.type is AccountType.CREDIT_CARD and not a.archived and a.id in latest
    }
    cards = card_payment_bills(posted, by_id, owed, finances.bills, today)
    bills = [b for b in finances.bills if not b.key.startswith("CARD:")] + cards
    events = checking_forecast(start, bills, income, investing, by_id, today)
    current = {c.category: c.spent for c in finances.categories}
    pace = category_pace(today, posted, current)
    if "Everything else" in current:
        named = {c.category for c in finances.categories}
        pace["Everything else"] = current["Everything else"] + sum(
            (v - current.get(k, ZERO) for k, v in pace.items() if k not in named), ZERO
        )
    return ThisMonthView(
        today,
        finances,
        tuple(daily_spending(posted, by_id, today.year, today.month)),
        pace,
        start,
        tuple(events),
        pace_breakdown(today, finances.spent, posted, by_id, finances.bills),
        tuple(balance_by_day(start, [(e.day, e.amount) for e in events], today)),
        tuple(a.name for a in checking),
    )


def this_month_summary(view: ThisMonthView, hidden: bool) -> str:
    """This month summary template (canvas note "stm").

    1. You've spent {spent} of your {budget} {month} budget, and are on pace to finish
       {amount} {under | over} budget, est.
    2. {count} bills, {total} in all, are due by {date 30 days out}.
    """
    f = view.finances
    month = calendar.month_name[view.today.month]
    first = (
        f"You’ve spent {fmt.money(f.spent, hidden=hidden)} of your "
        f"{fmt.money(f.budget, hidden=hidden)} {month} budget"
    )
    if not f.budget_ready:
        first = (
            f"You’ve spent {fmt.money(f.spent, hidden=hidden)} in {month} so far. Your budget "
            "appears once Pyggy has a full month of your spending"
        )
    if f.pace.reliable and f.budget_ready:
        diff = -view.over_by
        first += (
            f", and are on pace to finish {fmt.money(abs(diff), hidden=hidden)} "
            f"{'under' if diff >= 0 else 'over'} budget, est."
        )
    else:
        first += "."
    bills = f.bills_due
    end = view.today + timedelta(days=30)
    total = sum((b.amount for b in bills), ZERO)
    second = (
        (
            f"{len(bills)} bills, {fmt.money(total, hidden=hidden)} in all, are due by "
            if len(bills) != 1
            else f"One bill, {fmt.money(total, hidden=hidden)}, is due by "
        )
        + f"{calendar.month_abbr[end.month]} {end.day}."
        if bills
        else "No repeating bills are due in the next 30 days."
    )
    return f"{first} {second}"


def by_category(view: ThisMonthView) -> Mapping[str, tuple[Decimal, Decimal, Decimal]]:
    return {
        c.category: (c.spent, c.budget, view.category_pace.get(c.category, c.spent))
        for c in view.finances.categories
    }

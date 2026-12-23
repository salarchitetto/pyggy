"""Budgets and month pace.

- A category's budget is what the user set, or else the median of its last 12 complete
  months ("your typical month", an estimate).
- Pace projects the month's finish as: spent so far + what typically gets spent in the rest
  of the month (average over recent complete months). A straight-line projection would
  wrongly put every month over budget the day rent is paid.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median

from finance_core.dates import Month
from finance_core.ledger.real_spending import UNCATEGORIZED, MonthlySpending
from finance_core.models import Transaction, TxnKind

ZERO = Decimal(0)
SPENDING_KINDS = frozenset(
    {TxnKind.SPENDING, TxnKind.REFUND, TxnKind.RENT_BY_CHECK, TxnKind.LOAN_PAYMENT}
)


@dataclass(frozen=True, slots=True)
class CategoryBudget:
    category: str
    budget: Decimal
    spent: Decimal
    is_estimate: bool  # True when the budget is the typical month, not set by the user

    @property
    def left(self) -> Decimal:
        return self.budget - self.spent

    @property
    def over(self) -> bool:
        return self.spent > self.budget


def typical_by_category(
    history: Sequence[MonthlySpending],
    months: int = 12,
) -> dict[str, Decimal]:
    """Median spend per category over the last ``months`` complete months (missing = 0)."""
    recent = list(history)[-months:]
    if not recent:
        return {}
    categories = {c for m in recent for c in m.by_category}
    return {
        c: Decimal(str(median([m.by_category.get(c, ZERO) for m in recent]))).quantize(Decimal(1))
        for c in categories
    }


def category_budgets(
    this_month: MonthlySpending,
    history: Sequence[MonthlySpending],
    user_budgets: Mapping[str, Decimal] | None = None,
    typical: Mapping[str, Decimal] | None = None,
) -> list[CategoryBudget]:
    """Every category that has a budget or spending this month, largest budget first.

    Spending is the "after" figure: paybacks lower their purchase's category and a
    partner's rent share lowers Rent. ``typical``: the profile's normal months, when known."""
    typical = dict(typical) if typical is not None else typical_by_category(history)
    user = dict(user_budgets or {})
    spent_by = this_month.after_by_category or this_month.by_category
    names = set(typical) | set(user) | set(spent_by)
    rows = []
    for name in names:
        spent = spent_by.get(name, ZERO)
        if name in user:
            budget = user[name]
        elif name in typical:
            budget = typical[name]
        else:
            budget = max(spent, ZERO)  # no usual month yet: not "over" anything
        if budget == 0 and spent == 0:
            continue
        rows.append(CategoryBudget(name, budget, spent, name not in user))
    return sorted(rows, key=lambda r: (-r.budget, -r.spent, r.category))


def group_small(
    rows: Sequence[CategoryBudget], keep: int = 8, other: str = "Everything else"
) -> list[CategoryBudget]:
    """Keep the largest ``keep`` categories; fold the rest into one row."""
    # "Uncategorized" is never folded away: it's spending that still needs sorting.
    unsorted = [r for r in rows if r.category == UNCATEGORIZED]
    rows = [r for r in rows if r.category != UNCATEGORIZED]
    if len(rows) <= keep + 1:
        return list(rows) + unsorted
    head, tail = list(rows[:keep]), rows[keep:]
    head.append(
        CategoryBudget(
            other,
            sum((r.budget for r in tail), ZERO),
            sum((r.spent for r in tail), ZERO),
            any(r.is_estimate for r in tail),
        )
    )
    return head + unsorted


def _share_after_day(txns: Iterable[Transaction], month: Month, day_fraction: float) -> Decimal:
    days = calendar.monthrange(month.year, month.month)[1]
    cutoff = max(1, round(day_fraction * days))
    return sum(
        (
            -t.amount
            for t in txns
            if t.posted in month and t.posted.day > cutoff and t.kind in SPENDING_KINDS
        ),
        ZERO,
    )


@dataclass(frozen=True, slots=True)
class Pace:
    spent: Decimal
    budget: Decimal
    projected: Decimal
    days_left: int
    day_fraction: float  # share of the month gone, 0..1
    reliable: bool  # False before day 5: too little spending to project from

    @property
    def difference(self) -> Decimal:
        """Positive = projected under budget by this much."""
        return self.budget - self.projected


def month_pace(
    today: date,
    spent: Decimal,
    budget: Decimal,
    transactions: Sequence[Transaction],
    lookback: int = 6,
) -> Pace:
    month = Month.of(today)
    days = calendar.monthrange(today.year, today.month)[1]
    fraction = today.day / days
    previous = [month.shift(-i) for i in range(1, lookback + 1)]
    rest = [_share_after_day(transactions, m, fraction) for m in previous]
    typical_rest = sum(rest, ZERO) / len(rest) if rest else ZERO
    return Pace(
        spent,
        budget,
        (spent + typical_rest).quantize(Decimal("0.01")),
        days - today.day,
        fraction,
        today.day >= 5,
    )


def user_budget_total(by_category: Mapping[str, Decimal]) -> Decimal:
    return sum(by_category.values(), ZERO)


def months_with_spending(history: Iterable[MonthlySpending]) -> dict[Month, Decimal]:
    totals: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    for m in history:
        totals[m.month] += m.gross
    return dict(totals)


def category_pace(
    today: date,
    transactions: Sequence[Transaction],
    current: Mapping[str, Decimal],
    lookback: int = 6,
) -> dict[str, Decimal]:
    """Each category's projected finish: spent so far + its typical rest-of-month spending."""
    month = Month.of(today)
    days = calendar.monthrange(today.year, today.month)[1]
    fraction = today.day / days
    rest: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for back in range(1, lookback + 1):
        m = month.shift(-back)
        cutoff = max(1, round(fraction * calendar.monthrange(m.year, m.month)[1]))
        for t in transactions:
            if t.posted in m and t.posted.day > cutoff and t.kind in SPENDING_KINDS:
                name = (
                    "Rent" if t.kind is TxnKind.RENT_BY_CHECK else (t.category or "Uncategorized")
                )
                rest[name] += -t.amount
    names = set(current) | set(rest)
    return {n: (current.get(n, ZERO) + rest[n] / lookback).quantize(Decimal("0.01")) for n in names}

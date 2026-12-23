"""Plain data for Where it went: this month by category, and against last year.

Transfers, investing and card payments are never counted as spending (canvas note).
Comparisons always use the same days in both periods.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from finance_core.budget import SPENDING_KINDS
from finance_core.dates import Month
from finance_core.models import Account, Transaction, TxnKind
from finance_core.profile import Profile
from pyggy.viewmodels import format as fmt

ZERO = Decimal(0)
LARGE_SHARE = Decimal("0.05")  # a purchase is large at 5% of a month's take-home (canvas)


def _spend(t: Transaction, accounts: Mapping[str, Account]) -> Decimal:
    account = accounts.get(t.account_id)
    if t.pending or account is None or t.kind not in SPENDING_KINDS:
        return ZERO
    if t.kind is TxnKind.LOAN_PAYMENT and account.is_liability:
        return ZERO
    return -t.amount


spend_amount = _spend  # how much a transaction adds to spending (negative for a refund)


def _category(t: Transaction) -> str:
    return "Rent" if t.kind is TxnKind.RENT_BY_CHECK else (t.category or "Uncategorized")


@dataclass(frozen=True)
class CategoryLine:
    name: str
    spent: Decimal
    usual: Decimal | None  # None: under 3 full months, so nothing is "usual" yet
    share: Decimal  # of this month's spending
    trend: tuple[Decimal, ...]  # last 12 months, oldest first


@dataclass(frozen=True)
class GroupCompare:
    name: str
    last: Decimal
    this: Decimal
    count_last: int
    count_this: int

    @property
    def change(self) -> Decimal | None:
        return None if self.last == 0 else self.this / self.last - 1

    def mostly_because(self) -> str:
        if self.count_last == 0 or self.count_this == 0:
            return "new" if self.count_last == 0 else "stopped"
        each_last = self.last / self.count_last
        more_often = (self.count_this - self.count_last) * each_last
        pricier = self.this - self.last - more_often
        if abs(more_often) >= abs(pricier):
            return "more purchases" if more_often > 0 else "fewer purchases"
        return "higher prices" if pricier > 0 else "lower prices"


@dataclass(frozen=True)
class WhereView:
    today: date
    spent: Decimal
    purchases: int
    same_days_last_month: Decimal
    categories: tuple[CategoryLine, ...]
    usual_label: str
    months: tuple[Month, ...]
    worth_checking: int
    last_year: int
    compare: tuple[GroupCompare, ...]
    pay_last: Decimal
    pay_this: Decimal
    large: tuple[Transaction, ...]
    month_pay: Decimal

    @property
    def top_after_rent(self) -> CategoryLine | None:
        """Largest real category: not rent, and not money still waiting to be sorted."""
        return next(
            (c for c in self.categories if c.name not in ("Rent", "Uncategorized") and c.spent > 0),
            None,
        )

    @property
    def rent_paid(self) -> bool:
        return any(c.name == "Rent" and c.spent > 0 for c in self.categories)


def build_where(
    *,
    today: date,
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    review_count: int,
    period: int = 0,
    by_merchant: bool = False,
    large_share: Decimal = LARGE_SHARE,
    profile: Profile | None = None,
    month_pay: Decimal | None = None,
) -> WhereView:
    """With the profile, months and "usual" come from it (after paybacks and rent share),
    so every tab shows the same figures. Without it (tests), from the transactions."""
    month = Month.of(today)
    prev = month.shift(-1)
    day = today.day
    spent = sum((_spend(t, accounts) for t in posted if t.posted in month), ZERO)
    purchases = sum(1 for t in posted if t.posted in month and _spend(t, accounts) > 0)
    cutoff = min(day, prev.last_day.day)
    last_same = sum(
        (_spend(t, accounts) for t in posted if t.posted in prev and t.posted.day <= cutoff), ZERO
    )

    months = tuple(month.shift(-i) for i in range(11, -1, -1))
    by_cat: dict[str, dict[Month, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for t in posted:
        amount = _spend(t, accounts)
        m = Month.of(t.posted)
        if amount and m in months:
            by_cat[_category(t)][m] += amount
    usual_months = [month.shift(-i) for i in range(6, 0, -1)]
    if profile is not None:
        by_cat = defaultdict(lambda: defaultdict(lambda: ZERO))
        for pm in profile.months:
            if pm.month in months:
                for name, amount in pm.by_category.items():
                    by_cat[name][pm.month] = amount
        this = profile.month(month)
        if this is not None:
            spent = this.spending
    lines = []
    for name, per in by_cat.items():
        now = per.get(month, ZERO)
        usual: Decimal | None
        if profile is not None:
            usual = profile.normal(name)  # None with under 3 full months: not sure yet
        else:
            usual = Decimal(str(median([per.get(m, ZERO) for m in usual_months]))).quantize(
                Decimal(1)
            )
        if now == 0 and not usual:
            continue
        lines.append(
            CategoryLine(
                name,
                now,
                usual,
                now / spent if spent else ZERO,
                tuple(per.get(m, ZERO) for m in months),
            )
        )
    lines.sort(key=lambda c: c.spent, reverse=True)
    label = (
        f"{calendar.month_name[usual_months[0].month]} to "
        f"{calendar.month_name[usual_months[-1].month]}"
    )

    # against last year: the same days
    start_this = [date(today.year, 1, 1), (month.shift(-2)).first_day, month.first_day][period]
    start_last = date(start_this.year - 1, start_this.month, 1)
    end_last = date(today.year - 1, today.month, min(today.day, 28))
    groups: dict[str, list[Decimal | int]] = defaultdict(lambda: [ZERO, ZERO, 0, 0])
    pay_this = pay_last = ZERO
    for t in posted:
        if t.pending:
            continue
        in_this = start_this <= t.posted <= today
        in_last = start_last <= t.posted <= end_last
        if not (in_this or in_last):
            continue
        account = accounts.get(t.account_id)
        if t.kind is TxnKind.INCOME and account is not None and account.is_cash:
            if in_this:
                pay_this += t.amount
            else:
                pay_last += t.amount
            continue
        amount = _spend(t, accounts)
        if not amount:
            continue
        key = (t.merchant or t.description.title()) if by_merchant else _category(t)
        g = groups[key]
        if in_this:
            g[1] += amount
            g[3] += 1
        else:
            g[0] += amount
            g[2] += 1
    compare = sorted(
        (
            GroupCompare(k, Decimal(v[0]), Decimal(v[1]), int(v[2]), int(v[3]))
            for k, v in groups.items()
        ),
        key=lambda g: g.this - g.last,
        reverse=True,
    )

    incomes = [
        t.amount
        for t in posted
        if t.kind is TxnKind.INCOME and today - timedelta(days=180) <= t.posted <= today
    ]
    if month_pay is None:  # take-home a month, as Suggestions and Your profile show it
        month_pay = sum(incomes, ZERO) / 6 if incomes else ZERO
    large = tuple(
        sorted(
            (
                t
                for t in posted
                if t.posted.year == today.year
                and _spend(t, accounts) >= month_pay * large_share > 0
                and _category(t) not in ("Rent",)
                and t.kind is TxnKind.SPENDING
            ),
            key=lambda t: t.posted,
            reverse=True,
        )[:12]
    )
    return WhereView(
        today,
        spent,
        purchases,
        last_same,
        tuple(lines),
        label,
        months,
        review_count,
        today.year - 1,
        tuple(compare),
        pay_last,
        pay_this,
        large,
        month_pay,
    )


def where_summary(v: WhereView, hidden: bool) -> str:
    """1. You've spent {spent} in {month}, {amount} {less | more} than by this day in {last
    month}. 2. After rent, {category} is the largest category, at {amount}."""
    month = calendar.month_name[v.today.month]
    last = calendar.month_name[Month.of(v.today).shift(-1).month]
    diff = v.spent - v.same_days_last_month
    first = (
        f"You’ve spent {fmt.money(v.spent, hidden=hidden)} in {month}, "
        f"{fmt.money(abs(diff), hidden=hidden)} {'less' if diff < 0 else 'more'} than by "
        f"this day in {last}."
    )
    top = v.top_after_rent
    second = (
        f" {'After rent, ' + top.name.lower() if v.rent_paid else top.name} is the largest "
        "category, at "
        f"{fmt.money(top.spent, hidden=hidden)}."
        if top
        else ""
    )
    return first + second


def last_year_summary(v: WhereView, hidden: bool) -> str:
    """Against last year template (canvas note "swi2")."""
    total_last = sum((g.last for g in v.compare), ZERO)
    total_this = sum((g.this for g in v.compare), ZERO)
    if not total_last or not v.pay_last:
        return "Not enough history yet to compare with last year."
    spend_change = total_this / total_last - 1
    pay_change = v.pay_this / v.pay_last - 1 if v.pay_last else ZERO
    share_now = total_this / v.pay_this if v.pay_this else ZERO
    share_then = total_last / v.pay_last
    gap = (share_now - share_then) * 100
    if abs(gap) < Decimal("0.05"):
        size = "the same"
    elif abs(gap) < 1:
        size = "a slightly bigger" if gap > 0 else "a slightly smaller"
    else:
        size = "a bigger" if gap > 0 else "a smaller"
    first = (
        f"You’ve spent {abs(spend_change):.0%} {'more' if spend_change >= 0 else 'less'} "
        f"than in the same days of {v.last_year}, and your pay is "
        f"{'up' if pay_change >= 0 else 'down'} {abs(pay_change):.0%}, so spending takes "
        f"{size} share of your pay."
    )
    rose = [g for g in v.compare if g.change is not None and g.change > 0]
    if rose:
        top = max(rose, key=lambda g: g.this - g.last)
        first += f" {top.name} rose the most, up {top.change:.0%}."
    return first

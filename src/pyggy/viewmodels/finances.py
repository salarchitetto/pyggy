"""Everything the Finances tab shows, as plain data (built on a worker thread)."""

from __future__ import annotations

import calendar
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from finance_core.budget import CategoryBudget, Pace, category_budgets, group_small, month_pace
from finance_core.cashflow import CashRunway, MonthlyCashFlow
from finance_core.dates import Month
from finance_core.ledger.real_spending import MonthlySpending
from finance_core.models import Account, BalanceSnapshot, Transaction, TxnKind
from finance_core.month_ahead import PaceBreakdown, pace_breakdown
from finance_core.networth import NetWorth, latest_snapshots, net_worth
from finance_core.profile import Profile
from finance_core.recurring import Bill, due_within, find_bills
from pyggy.viewmodels import format as fmt

ZERO = Decimal(0)
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


@dataclass(frozen=True)
class AccountLine:
    account: Account
    balance: Decimal  # signed: debts negative
    change: Decimal | None  # since last month end
    as_of: datetime | None


@dataclass(frozen=True)
class RunwaySegment:
    label: str
    filled: float  # 0..1
    align_right: bool  # the current month fills from the right (what's left of it)


@dataclass(frozen=True)
class FlowBreakdown:
    """Where take-home pay went (Finances, "Where your pay went"): spending by category,
    invested and what was left. Categories add up to real spending."""

    label: str  # "2026 so far" or "The last full month"
    period: str  # "This year" or the month's name, for the switch
    take_home: Decimal
    categories: tuple[tuple[str, Decimal], ...]  # largest first; top 8, then "Everything else"
    invested: Decimal
    left_over: Decimal  # may be negative when more went out than came in

    @property
    def spent(self) -> Decimal:
        return sum((v for _n, v in self.categories), ZERO)


def flow_breakdown(
    flows: Sequence[MonthlyCashFlow],
    label: str,
    period: str,
    top: int = 8,
    invested_override: Decimal | None = None,
) -> FlowBreakdown:
    """Categories come before repayments in the ledger, so a partner's rent share comes off
    Rent and any other repayments are spread across categories in proportion; that way the
    categories add up to the same real spending as the month table."""
    take = sum((f.take_home for f in flows), ZERO)
    real = sum((f.real_spending for f in flows), ZERO)
    invested = (
        invested_override
        if invested_override is not None
        else sum((f.invested_from_checking for f in flows), ZERO)
    )
    totals: dict[str, Decimal] = {}
    for m in (f.spending for f in flows):
        if m.after_by_category:
            # after paybacks and rent share: already adds up to real spending
            for name, amount in m.after_by_category.items():
                totals[name] = totals.get(name, ZERO) + amount
            continue
        for name, amount in m.by_category.items():
            totals[name] = totals.get(name, ZERO) + amount
        if m.partner_rent_share_applied and "Rent" in totals:
            totals["Rent"] -= m.partner_rent_share_applied
    totals = {k: v for k, v in totals.items() if v > 0}
    gross = sum(totals.values(), ZERO)
    if gross > 0 and real > 0 and gross != real:
        totals = {k: v * real / gross for k, v in totals.items()}
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    head = [(k, v) for k, v in ranked if k != "Everything else"][:top]
    rest = sum((v for k, v in ranked if (k, v) not in head), ZERO)
    cats = head + ([("Everything else", rest)] if rest > 0 else [])
    return FlowBreakdown(label, period, take, tuple(cats), invested, take - real - invested)


@dataclass(frozen=True)
class FinancesView:
    today: date
    has_data: bool
    net_worth: NetWorth
    net_worth_change: Decimal | None
    last_month_end: date
    runway: CashRunway
    runway_until: date | None
    runway_segments: tuple[RunwaySegment, ...]
    runway_months_label: str  # "Jun to Nov"
    pace: Pace
    categories: tuple[CategoryBudget, ...]
    bills_due: tuple[Bill, ...]
    bills: tuple[Bill, ...]
    year: int
    year_flows: tuple[MonthlyCashFlow, ...]
    paychecks_this_month: int
    accounts: tuple[AccountLine, ...]
    reauth_banks: tuple[str, ...] = ()
    net_worth_series: tuple[Decimal, ...] = ()  # month ends, oldest first, then today
    net_worth_dates: tuple[date, ...] = ()  # the date of each point in net_worth_series
    flow_year: FlowBreakdown | None = None
    flow_month: FlowBreakdown | None = None
    # invested each month from the bank (IRA, brokerage): the same figure in every view
    invested_by_month: Mapping[Month, Decimal] = field(default_factory=dict)
    k401_by_month: Mapping[Month, Decimal] = field(default_factory=dict)  # with the match
    money_in_known: bool = False  # the two above came from money in by month
    notes: tuple[str, ...] = field(default_factory=tuple)
    budget_ready: bool = True  # False until there's a full month of every account's spending
    # How the month's pace is worked out (This month shows each line); ``pace.projected`` is
    # its total, so Finances, This month, Today and the assistant give one "on pace" figure.
    pace_breakdown: PaceBreakdown | None = None

    @property
    def budget(self) -> Decimal:
        return self.pace.budget

    def month_invested(self, f: MonthlyCashFlow) -> Decimal:
        """Invested from the bank in a month (IRA, brokerage): money in by month, the figure
        "Where your pay went" and Retirement use (nothing for a month with none)."""
        if self.money_in_known:
            return self.invested_by_month.get(f.month, ZERO)
        return f.invested_from_checking

    def month_401k(self, f: MonthlyCashFlow) -> Decimal:
        """The 401(k) and match in a month, as Retirement counts them (from the paycheck
        settings, or the plan's own records when there are none)."""
        if self.money_in_known:
            return self.k401_by_month.get(f.month, ZERO)
        return f.k401

    @property
    def spent(self) -> Decimal:
        return self.pace.spent

    @property
    def over_categories(self) -> list[CategoryBudget]:
        return sorted(
            (c for c in self.categories if c.over and c.category != "Uncategorized"),
            key=lambda c: c.spent - c.budget,
            reverse=True,
        )


def _month_name(m: Month) -> str:
    return calendar.month_name[m.month]


def _short_date(d: date) -> str:
    return f"{calendar.month_abbr[d.month]} {d.day}"


def summary_text(view: FinancesView, hidden: bool = False) -> str:
    """The Finances summary, following the canvas template word for word.

    1. Net worth is {up | down} {change} since {last month end}, and {month} is on pace to
       finish {amount} {under | over} budget, est.  (pace clause dropped before day 5)
    2. Every category is within budget. / {category} is the only category over, by {amount}.
       / {count} categories are over, led by {category} at {amount}.
    """
    if not view.has_data:
        return (
            "Nothing here yet. Link an account or import a file, and this screen fills in "
            "on its own."
        )

    def money(value: Decimal) -> str:
        return fmt.money(abs(value), hidden=hidden)

    parts = []
    change = view.net_worth_change
    if not view.budget_ready:
        first = (
            "Net worth is " + fmt.money(view.net_worth.total, hidden=hidden)
            if change is None
            else f"Net worth is {'up' if change >= 0 else 'down'} {money(change)} since "
            f"{_short_date(view.last_month_end)}"
        )
        return (
            f"{first}. Your budget appears once Pyggy has a full month of your spending; "
            f"so far this month you’ve spent {money(view.spent)}."
        )
    if change is None:
        first = "Net worth is " + fmt.money(view.net_worth.total, hidden=hidden)
    else:
        first = (
            f"Net worth is {'up' if change >= 0 else 'down'} {money(change)} since "
            f"{_short_date(view.last_month_end)}"
        )
    if view.pace.reliable and view.budget > 0:
        diff = view.pace.difference
        month = _month_name(Month.of(view.today))
        first += (
            f", and {month} is on pace to finish {money(diff)} "
            f"{'under' if diff >= 0 else 'over'} budget, est."
        )
    else:
        first += "."
    parts.append(first)
    over = view.over_categories
    if not view.categories:
        pass
    elif not over:
        parts.append("Every category is within budget.")
    elif len(over) == 1:
        c = over[0]
        parts.append(f"{c.category} is the only category over, by {money(c.spent - c.budget)}.")
    else:
        c = over[0]
        parts.append(
            f"{len(over)} categories are over, led by {c.category} at {money(c.spent - c.budget)}."
        )
    return " ".join(parts)


def people_summary(
    view: FinancesView,
    person: int | None,
    names: Mapping[int, str],
    share: Decimal,
    hidden: bool = False,
) -> str:
    """The Finances summary with two people (canvas "Two people"), word for word:

    Together: Together you're worth {amount} and have spent {amount} in {month}. Joint
    accounts are counted once.
    One person: {Name} is worth {amount}, counting {share} of the joint accounts, and has
    spent {amount} in {month}. After rent, {category} is the largest category.
    """
    if not view.has_data:
        return summary_text(view, hidden)
    worth = fmt.money(view.net_worth.total, hidden=hidden)
    spent = fmt.money(view.spent, hidden=hidden)
    month = _month_name(Month.of(view.today))
    if person is None:
        return (
            f"Together you\u2019re worth {worth} and have spent {spent} in {month}. "
            "Joint accounts are counted once."
        )
    text = (
        f"{names[person]} is worth {worth}, counting {share:.0%} of the joint accounts, and "
        f"has spent {spent} in {month}."
    )
    rest = [
        c for c in view.categories if c.category not in ("Rent", "Uncategorized") and c.spent > 0
    ]
    if rest:
        top = max(rest, key=lambda c: c.spent)
        text += f" After rent, {top.category} is the largest category."
    return text


def cash_flow_note(view: FinancesView) -> str:
    """'401(k) comes out before take-home. December has one paycheck so far.'"""
    text = "401(k) comes out before take-home."
    month = Month.of(view.today)
    if view.year == month.year and view.today < month.last_day:
        n = view.paychecks_this_month
        word = NUMBER_WORDS.get(n, str(n))
        text += (
            f" {_month_name(month)} has {word} paycheck{'s' if n != 1 else ''} so far."
            if n
            else f" {_month_name(month)} has no paychecks yet."
        )
    return text


def runway_detail(view: FinancesView) -> str:
    until = view.runway_until
    if until is None:
        return "Needs a few months of spending first"
    part = "early" if until.day <= 10 else "mid" if until.day <= 20 else "late"
    year = f" {until.year}" if (until - view.today).days > 330 else ""
    return f"Cash lasts into {part} {calendar.month_name[until.month]}{year}"


def _segments(today: date, until: date | None, cap: int = 8) -> tuple[RunwaySegment, ...]:
    if until is None:
        return ()
    start = Month.of(today)
    segments: list[RunwaySegment] = []
    m = start
    while len(segments) < cap:
        first, last = m.first_day, m.last_day
        days = (last - first).days + 1
        begin = today if m == start else first
        end = min(last, until)
        filled = max(0.0, ((end - begin).days + 1) / days) if end >= begin else 0.0
        segments.append(RunwaySegment(calendar.month_abbr[m.month], min(1.0, filled), m == start))
        if until <= last:
            break
        m = m.shift(1)
    return tuple(segments)


def build_finances(
    *,
    now: datetime,
    accounts: Sequence[Account],
    balances: Sequence[BalanceSnapshot],
    posted: Sequence[Transaction],
    spending: Mapping[Month, MonthlySpending],
    year_flows: Sequence[MonthlyCashFlow],
    runway: CashRunway,
    user_budgets: Mapping[str, Decimal] | None = None,
    reauth_banks: Iterable[str] = (),
    profile: Profile | None = None,
    invested_outside_pay: Mapping[Month, Decimal] | None = None,
    k401_by_month: Mapping[Month, Decimal] | None = None,
) -> FinancesView:
    today = now.astimezone().date()
    month = Month.of(today)
    last_month_end = month.shift(-1).last_day
    month_end_time = datetime.combine(last_month_end, datetime.max.time(), now.tzinfo)

    nw = net_worth(accounts, balances, now)
    nw_before = net_worth(accounts, balances, month_end_time)
    change = nw.total - nw_before.total if nw_before.lines else None

    latest = latest_snapshots(balances, now)
    earlier = latest_snapshots(balances, month_end_time)
    lines = []
    for line in nw.lines:
        a = line.account
        sign = -1 if a.is_liability else 1
        before = earlier.get(a.id)
        lines.append(
            AccountLine(
                a,
                sign * line.snapshot.current,
                sign * (line.snapshot.current - before.current) if before else None,
                latest[a.id].as_of if a.id in latest else None,
            )
        )
    lines.sort(key=lambda ln: (ln.account.is_liability, -abs(ln.balance)))

    history = [spending[m] for m in sorted(spending) if m < month][-12:]
    this_month = spending.get(month, MonthlySpending(month))
    typical = (
        {n.name: n.normal for n in profile.normals if n.normal is not None}
        if profile is not None and profile.full_months >= 3
        else None
    )
    rows = group_small(category_budgets(this_month, history, user_budgets, typical))
    budget_total = sum((r.budget for r in rows), ZERO)
    by_id = {a.id: a for a in accounts}
    bills = find_bills(posted, by_id, today)
    due = due_within(bills, today)
    # On pace: spent so far, bills still due, and everyday spending at this month's rate. One
    # figure, worked out once here (This month shows how).
    breakdown = pace_breakdown(today, this_month.real, posted, by_id, bills)  # after paybacks
    pace = replace(
        month_pace(today, this_month.real, budget_total, posted),
        projected=breakdown.projected.quantize(Decimal("0.01")),
    )

    until = None
    if runway.months is not None:
        until = today + timedelta(days=float(runway.months) * 30.44)
    recent = [f.month for f in year_flows if f.month < month]
    complete = sorted({m for m in spending if m < month})[-6:]
    label = (
        (f"{calendar.month_abbr[complete[0].month]} to {calendar.month_abbr[complete[-1].month]}")
        if complete
        else ""
    )
    del recent

    # Twice a month for the last year (the 15th and each month end), then today: enough
    # points for the 3-month, 6-month and this-year views on the net worth tile.
    series: list[Decimal] = []
    series_dates: list[date] = []
    for back in range(12, -1, -1):
        m = month.shift(-back)
        for d in (m.first_day.replace(day=15), m.last_day):
            if d >= today:
                continue
            point = net_worth(
                accounts, balances, datetime.combine(d, datetime.max.time(), now.tzinfo)
            )
            if point.lines:
                series.append(point.total)
                series_dates.append(d)
    series.append(nw.total)
    series_dates.append(today)

    paychecks = sum(
        1
        for t in posted
        if t.kind is TxnKind.INCOME
        and t.posted in month
        and by_id.get(t.account_id) is not None
        and by_id[t.account_id].is_cash
    )
    return FinancesView(
        pace_breakdown=breakdown,
        budget_ready=profile is None or profile.full_months >= 1,
        today=today,
        has_data=bool(nw.lines),
        net_worth=nw,
        net_worth_change=change,
        last_month_end=last_month_end,
        runway=runway,
        runway_until=until,
        runway_segments=_segments(today, until),
        runway_months_label=label,
        pace=pace,
        categories=tuple(rows),
        bills_due=tuple(due),
        bills=tuple(bills),
        year=today.year,
        year_flows=tuple(year_flows),
        invested_by_month=dict(invested_outside_pay or {}),
        k401_by_month=dict(k401_by_month or {}),
        money_in_known=invested_outside_pay is not None,
        paychecks_this_month=paychecks,
        accounts=tuple(lines),
        reauth_banks=tuple(reauth_banks),
        net_worth_series=tuple(series),
        net_worth_dates=tuple(series_dates),
        flow_year=_flow(
            year_flows,
            lambda m: m.year == today.year and m <= Month.of(today),
            f"{today.year} so far",
            "This year",
            profile,
            invested_outside_pay,
        ),
        flow_month=_flow(
            year_flows,
            lambda m: m == Month.of(today).shift(-1),
            "The last full month",
            calendar.month_name[Month.of(today).shift(-1).month],
            profile,
            invested_outside_pay,
        ),
    )


def _flow(
    flows: Sequence[MonthlyCashFlow],
    keep: Callable[[Month], bool],
    label: str,
    period: str,
    profile: Profile | None = None,
    invested_by_month: Mapping[Month, Decimal] | None = None,
) -> FlowBreakdown | None:
    chosen = [f for f in flows if keep(f.month)]
    if not chosen or not any(f.take_home for f in chosen):
        return None
    # Only months where pay has been seen: a year with one month of pay history and twelve
    # months of investing would show a large, false "left over" below zero.
    first = min(f.month for f in chosen if f.take_home)
    if first > min(f.month for f in chosen):
        chosen = [f for f in chosen if f.month >= first]
        label = f"Since {calendar.month_name[first.month]} (your history starts there)"
    invested = None
    if invested_by_month is not None:
        # The same figure as "By month" and Retirement: what the accounts report or what left
        # the bank for them, whichever is larger, month by month (never the 401(k))
        invested = sum((v for m, v in invested_by_month.items() if keep(m) and m >= first), ZERO)
    elif profile is not None:
        # Invested by month, without the 401(k): it comes out before take-home pay
        invested = sum(
            (
                m.outside_payroll
                for m in profile.invested.months
                if keep(m.month) and m.month >= first
            ),
            ZERO,
        )
    return flow_breakdown(chosen, label, period, invested_override=invested)

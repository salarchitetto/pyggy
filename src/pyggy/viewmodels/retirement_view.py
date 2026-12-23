"""Retirement, in plain terms: what goes into each account each year, and where it leads.

- Past years come from what was actually invested (Plaid's deposits and buys, and 401(k)
  money from pay). This year is what's in so far plus the rest of the year at the current pace.
- Future years assume the current pace keeps going, in today's money, split across accounts the
  way it is now. Year-end balances come from the same projection Retirement and When to quit
  use, so the dates agree.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core.dates import Month

ZERO = Decimal(0)
KINDS = ("401(k)", "Employer match", "IRA & brokerage", "Other")


@dataclass(frozen=True)
class YearPlan:
    year: int
    age: int | None
    by_kind: Mapping[str, Decimal]
    year_end: Decimal | None  # invested at the end of the year, today's money
    kind: str  # "past", "now" (this year: so far plus the rest at the current pace), "future"

    @property
    def total(self) -> Decimal:
        return sum(self.by_kind.values(), ZERO)


@dataclass(frozen=True)
class Pace:
    """What goes in each month now, by kind (the last 12 complete months, averaged)."""

    by_kind: Mapping[str, Decimal]
    months_seen: int

    @property
    def total(self) -> Decimal:
        return sum(self.by_kind.values(), ZERO)


@dataclass(frozen=True)
class Outlook:
    pace: Pace
    years: tuple[YearPlan, ...]
    path_years: tuple[int, ...]  # the chart: one point a year
    path_mid: tuple[Decimal, ...]
    path_low: tuple[Decimal, ...]
    path_high: tuple[Decimal, ...]
    enough: Decimal
    reach_year: int | None
    reach_age: int | None
    notes: tuple[str, ...] = field(default_factory=tuple)


def _kind_of(acct_id: str, accounts: Mapping[str, Any]) -> str:
    from pyggy.viewmodels.whatif import account_of

    if acct_id == "401(k)":
        return "401(k)"
    a = accounts.get(acct_id)
    if a is None:
        return "Other"
    return {"workplace": "401(k)", "ira": "IRA & brokerage", "taxable": "IRA & brokerage"}.get(
        account_of(a), "Other"
    )


def by_month_and_kind(
    invested_months: Sequence[Any],
    accounts: Mapping[str, Any],
    from_checking: Mapping[Month, Decimal] | None = None,
) -> dict[Month, dict[str, Decimal]]:
    """Money in by month and kind. ``from_checking``: money moved from checking or savings to
    a brokerage or IRA that month (Vanguard, Fidelity...). A brokerage often shares only a few
    months of its own history, so each month uses the larger of what it reports and what left
    the bank for it."""
    out: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for m in invested_months:
        for acct, am in m.by_account.items():
            kind = _kind_of(acct, accounts)
            if am.from_you:
                out[m.month][kind] += am.from_you
            if am.match:
                out[m.month]["Employer match"] += am.match
    for month, amount in (from_checking or {}).items():
        if amount > out[month]["IRA & brokerage"]:
            out[month]["IRA & brokerage"] = amount
    return out


def pace(per_month: Mapping[Month, Mapping[str, Decimal]], today: date) -> Pace:
    this = Month.of(today)
    done = sorted(m for m in per_month if m < this)[-12:]
    if not done:
        return Pace({}, 0)
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for m in done:
        for k, v in per_month[m].items():
            sums[k] += v
    n = len(done)
    return Pace({k: (v / n).quantize(Decimal(1)) for k, v in sums.items() if v}, n)


def annual_pace(
    per_month: Mapping[Month, Mapping[str, Decimal]],
    today: date,
    limits: Mapping[str, Decimal] | None = None,
) -> dict[str, Decimal]:
    """What goes in over a year, by kind: this year so far, annualised (from March on), or last
    year's total earlier in the year. A 401(k) or IRA never goes past its IRS limit, so someone
    who maxes them out is shown maxing them out."""
    limits = dict(limits or {})
    done = today.month - 1  # complete months this year
    if done >= 2:
        sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for m, vals in per_month.items():
            if m.year == today.year and m.month <= done:
                for k, v in vals.items():
                    sums[k] += v
        out = {k: v * 12 / done for k, v in sums.items()}
    else:
        out = defaultdict(lambda: ZERO)
        for m, vals in per_month.items():
            if m.year == today.year - 1:
                for k, v in vals.items():
                    out[k] += v
        out = dict(out)
    for k, cap in limits.items():
        if k in out and cap:
            out[k] = min(out[k], cap)
    return {k: v.quantize(Decimal(1)) for k, v in out.items() if v}


def build_outlook(
    retirement: Any,
    invested_months: Sequence[Any],
    accounts: Mapping[str, Any],
    plan: Any,
    today: date,
    years_ahead: int = 10,
    limits: Mapping[str, Decimal] | None = None,
    from_checking: Mapping[Month, Decimal] | None = None,
) -> Outlook:
    """``plan``: a ``viewmodels.whatif.Plan`` (the sliders and ticks Retirement shows)."""
    r = retirement
    per_month = by_month_and_kind(invested_months, accounts, from_checking)
    yearly = annual_pace(per_month, today, limits)
    per_m = {k: (v / 12).quantize(Decimal(1)) for k, v in yearly.items()}
    p = Pace(per_m, len([m for m in per_month if m < Month.of(today)]))
    # The slider can change the monthly amount: scale the split to match.
    target = plan.monthly
    split = dict(per_m)
    total = sum(split.values(), ZERO)
    if total > 0 and abs(target - total) >= 100:  # the slider moves in $100 steps
        split = {k: (v * target / total).quantize(Decimal(1)) for k, v in split.items()}
    elif total == 0 and target > 0:
        split = {"Other": target}
    o = plan.outlook(r)
    months_left = 12 - today.month
    age_now = r.age

    def age(year: int) -> int | None:
        return None if age_now is None else age_now + (year - today.year)

    def year_end(year: int) -> Decimal | None:
        idx = (year - today.year) * 12 + months_left
        series = o.mid.real
        return series[idx] if 0 <= idx < len(series) else None

    rows: list[YearPlan] = []
    past_years = sorted({m.year for m in per_month if m.year < today.year})
    for y in past_years:
        kinds: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for m, vals in per_month.items():
            if m.year == y:
                for k, v in vals.items():
                    kinds[k] += v
        rows.append(YearPlan(y, age(y), dict(kinds), None, "past"))
    so_far: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for m, vals in per_month.items():
        if m.year == today.year and m <= Month.of(today):
            for k, v in vals.items():
                so_far[k] += v
    rest = {k: v * months_left for k, v in split.items()}
    now_kinds = {k: so_far.get(k, ZERO) + rest.get(k, ZERO) for k in set(so_far) | set(rest)}
    for k, cap in (limits or {}).items():
        if k in now_kinds and cap:
            now_kinds[k] = min(now_kinds[k], cap)
    rows.append(YearPlan(today.year, age(today.year), now_kinds, year_end(today.year), "now"))
    from finance_core.retirement import month_to_date

    reach_year = month_to_date(r.today, o.reach_mid).year if o.reach_mid is not None else None
    for y in range(today.year + 1, today.year + years_ahead + 1):
        kinds = {k: v * 12 for k, v in split.items()}
        for k, cap in (limits or {}).items():
            if k in kinds and cap:
                kinds[k] = min(kinds[k], cap)  # in today's money: the limit rises with prices
        rows.append(YearPlan(y, age(y), kinds, year_end(y), "future"))
    # The chart: today to a few years past "enough" (or 30 years).
    end = (reach_year + 3) if reach_year else today.year + 30
    end = min(end, today.year + 45)
    ys = tuple(range(today.year, end + 1))

    def at(series: Sequence[Decimal], y: int) -> Decimal:
        idx = min(len(series) - 1, max(0, (y - today.year) * 12))
        return series[idx]

    notes = []
    if p.months_seen < 6:
        notes.append(
            f"Based on {p.months_seen} month{'s' if p.months_seen != 1 else ''} of history so "
            "far; it settles as more arrives."
        )
    return Outlook(
        pace=p,
        years=tuple(rows),
        path_years=ys,
        path_mid=tuple(at(o.mid.real, y) for y in ys),
        path_low=tuple(at(o.low.real, y) for y in ys),
        path_high=tuple(at(o.high.real, y) for y in ys),
        enough=o.enough,
        reach_year=reach_year,
        reach_age=age(reach_year) if reach_year else None,
        notes=tuple(notes),
    )


def limits_for(
    profile: Mapping[str, Any], tax_years: Mapping[int, Any], today: date
) -> dict[str, Decimal]:
    """This year's IRS limits for the person: 401(k) deferrals and IRA contributions."""
    from finance_core.tax import choose_year, k401_employee_limit

    if not tax_years:
        return {}
    ty = choose_year(tax_years, today.year).tax_year
    birth = (profile or {}).get("birth_year")
    age = today.year - int(birth) if birth else 40
    ira = ty.ira_limit + (ty.ira_catch_up_50 if age >= 50 else ZERO)
    return {"401(k)": k401_employee_limit(ty, age), "IRA": ira}


def checking_to_investments(money: Any) -> dict[Month, Decimal]:
    """Money moved from the bank into brokerages and IRAs, by month (net, never below 0):
    what went in beyond the 401(k) and match that came out of pay."""
    out: dict[Month, Decimal] = {}
    for m in getattr(money, "months", ()):
        from_pay = m.invested - m.invested_outside_payroll
        moved = m.into_investments - from_pay
        if moved > 0:
            out[m.month] = moved
    return out


def monthly_pace(
    invested_months: Sequence[Any],
    accounts: Mapping[str, Any],
    today: date,
    limits: Mapping[str, Decimal],
    from_checking: Mapping[Month, Decimal] | None = None,
) -> Decimal | None:
    """Investing a month at this year's pace (the figure Retirement and When to quit start at)."""
    yearly = annual_pace(by_month_and_kind(invested_months, accounts, from_checking), today, limits)
    total = sum(yearly.values(), ZERO)
    return (total / 12).quantize(Decimal(1)) if total > 0 else None


def kinds_in(rows: Sequence[YearPlan]) -> list[str]:
    seen = {k for r in rows for k, v in r.by_kind.items() if v}
    return [k for k in KINDS if k in seen]

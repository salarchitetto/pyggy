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
KINDS = ("401(k)", "Employer match", "IRA", "Brokerage", "Other")
OUTSIDE_PAY = ("IRA", "Brokerage", "Other")  # what comes from the bank, not from pay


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
    return {"workplace": "401(k)", "ira": "IRA", "taxable": "Brokerage"}.get(account_of(a), "Other")


def by_month_and_kind(
    invested_months: Sequence[Any],
    accounts: Mapping[str, Any],
    from_checking: Mapping[Month, Decimal] | None = None,
    ira_bank: Sequence[Any] = (),
    ira_caps: Mapping[int, Decimal] | None = None,
) -> dict[Month, dict[str, Decimal]]:
    """Money in by month and kind: the one figure Finances, Retirement and the planner use.

    ``from_checking``: money moved from checking or savings to a brokerage or IRA that month
    (Vanguard, Fidelity...). A brokerage often shares only a few months of its own history, so
    each month uses the larger of what the accounts report and what left the bank for them.
    ``ira_bank``: transfers recognised as IRA contributions (``finance_core.invested.
    ira_from_bank``); the rest of the bank money is brokerage. ``ira_caps``: the IRA limit by
    year. An IRA can't take more than that, so anything past it in a year is cash already in
    the account being invested, not new money."""
    out: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for m in invested_months:
        for acct, am in m.by_account.items():
            kind = _kind_of(acct, accounts)
            if am.from_you:
                out[m.month][kind] += am.from_you
            if am.match:
                out[m.month]["Employer match"] += am.match
    ira_by_month: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    for t in ira_bank:
        ira_by_month[Month.of(t.day)] += t.amount
    for month in set(from_checking or {}) | set(ira_by_month):
        bank = (from_checking or {}).get(month, ZERO)
        row = out[month]
        reported = row["IRA"] + row["Brokerage"] + row["Other"]
        total = max(reported, bank)
        ira = max(row["IRA"], min(ira_by_month[month], bank))
        row["IRA"] = ira
        row["Brokerage"] = max(ZERO, total - ira - row["Other"])
    for year, cap in (ira_caps or {}).items():
        months = sorted((m for m in out if m.year == year), reverse=True)
        extra = sum((out[m]["IRA"] for m in months), ZERO) - cap
        known = {Month.of(t.day) for t in ira_bank}
        for m in months:  # trim months that aren't a recognised IRA transfer first
            if extra <= 0:
                break
            if m in known:
                continue
            cut = min(extra, out[m]["IRA"])
            out[m]["IRA"] -= cut
            extra -= cut
    return {m: {k: v for k, v in kinds.items() if v} for m, kinds in out.items()}


def outside_pay(per_month: Mapping[Month, Mapping[str, Decimal]]) -> dict[Month, Decimal]:
    """Invested each month from the bank (IRA, brokerage and other), not from pay."""
    return {m: sum((v.get(k, ZERO) for k in OUTSIDE_PAY), ZERO) for m, v in per_month.items()}


def ira_limits_by_year(
    profile: Mapping[str, Any], tax_years: Mapping[int, Any]
) -> tuple[dict[int, tuple[Decimal, ...]], dict[int, Decimal]]:
    """(possible IRA limits by year, to recognise a transfer; the person's limit by year)."""
    birth = (profile or {}).get("birth_year")
    possible: dict[int, tuple[Decimal, ...]] = {}
    caps: dict[int, Decimal] = {}
    for year, ty in tax_years.items():
        t = getattr(ty, "tax_year", ty)
        possible[int(year)] = (t.ira_limit, t.ira_limit + t.ira_catch_up_50)
        age = int(year) - int(birth) if birth else 40
        caps[int(year)] = t.ira_limit + (t.ira_catch_up_50 if age >= 50 else ZERO)
    return possible, caps


def money_in_by_month(
    money: Any,
    posted: Sequence[Any],
    accounts: Mapping[str, Any],
    profile: Mapping[str, Any],
    tax_years: Mapping[int, Any],
) -> tuple[dict[Month, dict[str, Decimal]], list[Any]]:
    """(money in by month and kind, the bank transfers recognised as IRA contributions)."""
    from finance_core.invested import IraTransfer, ira_from_bank
    from finance_core.models import TxnKind
    from pyggy.viewmodels.whatif import account_of

    possible, caps = ira_limits_by_year(profile, tax_years)
    has_ira = any(account_of(a) == "ira" for a in accounts.values())
    transfers = [
        (t.posted, -t.amount)
        for t in posted
        if has_ira
        and t.kind is TxnKind.INVESTMENT_CONTRIBUTION
        and t.amount < 0
        and accounts.get(t.account_id) is not None
        and accounts[t.account_id].is_cash
    ]
    recognised = ira_from_bank(transfers, possible)
    # Money seen arriving in an IRA from the bank (the IRA's side of the transfer): an IRA
    # contribution whatever the amount, as the IRA limit tracker counts it, so Retirement's
    # IRA column and the limit card agree. Never the same money twice.
    landed = [
        IraTransfer(t.posted, t.amount, t.posted.year)
        for t in posted
        if t.kind is TxnKind.INVESTMENT_CONTRIBUTION
        and t.amount > 0
        and not t.pending
        and accounts.get(t.account_id) is not None
        and account_of(accounts[t.account_id]) == "ira"
        and not any(r.amount == t.amount and abs((r.day - t.posted).days) <= 5 for r in recognised)
    ]
    ira = [*recognised, *landed]
    months = list(money.invested.months) if money is not None else []
    per_month = by_month_and_kind(months, accounts, checking_to_investments(money), ira, caps)
    return per_month, ira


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
    per_month: Mapping[Month, Mapping[str, Decimal]],
    plan: Any,
    today: date,
    years_ahead: int = 10,
    limits: Mapping[str, Decimal] | None = None,
) -> Outlook:
    """``plan``: a ``viewmodels.whatif.Plan`` (the sliders and ticks Retirement shows).
    ``per_month``: money in by month and kind (``money_in_by_month``)."""
    r = retirement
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
    per_month: Mapping[Month, Mapping[str, Decimal]],
    today: date,
    limits: Mapping[str, Decimal],
) -> Decimal | None:
    """Investing a month at this year's pace (the figure Retirement and When to quit start at)."""
    yearly = annual_pace(per_month, today, limits)
    total = sum(yearly.values(), ZERO)
    return (total / 12).quantize(Decimal(1)) if total > 0 else None


def kinds_in(rows: Sequence[YearPlan]) -> list[str]:
    seen = {k for r in rows for k, v in r.by_kind.items() if v}
    return [k for k in KINDS if k in seen]


@dataclass(frozen=True)
class InvestedRow:
    """One month on Money invested, from money in by month (the figure Retirement and
    Finances use): what came from pay (401(k)), from the bank (IRA, brokerage, other) and the
    employer's match. Reinvested dividends are shown beside it, as growth, not new money."""

    month: Month
    k401: Decimal
    from_bank: Decimal
    match: Decimal
    reinvested: Decimal = ZERO

    @property
    def from_you(self) -> Decimal:
        return self.k401 + self.from_bank

    @property
    def total(self) -> Decimal:
        return self.from_you + self.match


def invested_rows(
    per_month: Mapping[Month, Mapping[str, Decimal]],
    invested_months: Sequence[Any],
    year: int,
) -> list[InvestedRow]:
    """Every month of ``year`` with money in or dividends reinvested, oldest first."""
    reinvested = {m.month: m.reinvested for m in invested_months if m.month.year == year}
    months = sorted({m for m in per_month if m.year == year} | set(reinvested))
    rows = []
    for m in months:
        kinds = per_month.get(m, {})
        rows.append(
            InvestedRow(
                m,
                kinds.get("401(k)", ZERO),
                sum((kinds.get(k, ZERO) for k in OUTSIDE_PAY), ZERO),
                kinds.get("Employer match", ZERO),
                reinvested.get(m, ZERO),
            )
        )
    return rows


def invested_years(per_month: Mapping[Month, Mapping[str, Decimal]]) -> list[int]:
    """Years with money in, newest first."""
    return sorted({m.year for m, kinds in per_month.items() if any(kinds.values())}, reverse=True)


def by_kind(per_month: Mapping[Month, Mapping[str, Decimal]], year: int) -> dict[str, Decimal]:
    """Money in over ``year`` by kind (401(k), Employer match, IRA, Brokerage, Other)."""
    out: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for m, kinds in per_month.items():
        if m.year == year:
            for k, v in kinds.items():
                out[k] += v
    return {k: v for k, v in out.items() if v}

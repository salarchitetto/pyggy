"""Retirement tab figures, in plain data (no Qt): plan vs actual, the savings rate, the three
outlook scenarios, tax treatment, what the money is invested in, and the peer comparisons.

Everything is worked out from the household's own records; estimates are marked by the caller.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core.dates import Month
from finance_core.reference import ScfPeers, age_band, percentile_rank
from finance_core.retirement import Projection

ZERO = Decimal(0)
WITHDRAWAL = Decimal("0.04")  # the 4% rule of thumb for yearly income
SCENARIO_RATES = (
    ("Cautious", Decimal("0.03")),
    ("Middle", Decimal("0.05")),
    ("Strong", Decimal("0.07")),
)
MILESTONES = tuple(
    Decimal(x)
    for x in (100_000, 250_000, 500_000, 1_000_000, 2_000_000, 3_000_000, 5_000_000, 10_000_000)
)


# -- plan vs actual -----------------------------------------------------------------------


@dataclass(frozen=True)
class MonthIn:
    """Money in for one month, split the way the chart stacks it."""

    month: Month
    bank: Decimal  # moved from the bank to a brokerage or IRA
    k401: Decimal  # 401(k) from pay (worked out from pay settings: an estimate)
    match: Decimal  # employer match (also from pay settings)

    @property
    def total(self) -> Decimal:
        return self.bank + self.k401 + self.match


@dataclass(frozen=True)
class YearIn:
    year: int
    total: Decimal
    so_far: bool  # this year: only what's gone in so far
    first: int  # index of the year's first month on the chart
    last: int


@dataclass(frozen=True)
class PlanVsActual:
    months: tuple[Month, ...]
    actual: tuple[Decimal | None, ...]  # month-end invested, up to today
    mid: tuple[Decimal | None, ...]  # the projection from today (dollars of each month)
    low: tuple[Decimal | None, ...]
    high: tuple[Decimal | None, ...]
    plan: tuple[Decimal | None, ...]  # the plan Pyggy was given, when there is one
    today_index: int
    money_in: tuple[MonthIn | None, ...]  # None: nothing known for that month
    years: tuple[YearIn, ...]
    milestone: Decimal
    yearly_in: Decimal  # what the projection assumes goes in a year
    rate: Decimal


def split_month(kinds: Mapping[str, Decimal]) -> tuple[Decimal, Decimal, Decimal]:
    """(from the bank, 401(k), match) from ``retirement_view.by_month_and_kind`` kinds."""
    bank = kinds.get("IRA", ZERO) + kinds.get("Brokerage", ZERO) + kinds.get("Other", ZERO)
    return bank, kinds.get("401(k)", ZERO), kinds.get("Employer match", ZERO)


def milestone_above(value: Decimal) -> Decimal:
    """The first round amount above ``value`` ($250k, $500k, $1M...)."""
    return next((m for m in MILESTONES if m > value), MILESTONES[-1])


def _between(points: Sequence[tuple[date, Decimal]], day: date) -> Decimal | None:
    before = [(d, v) for d, v in points if d <= day]
    after = [(d, v) for d, v in points if d >= day]
    if not before or not after:
        return None
    (d0, v0), (d1, v1) = before[-1], after[0]
    if d1 == d0:
        return v0
    return v0 + (v1 - v0) * Decimal((day - d0).days) / Decimal((d1 - d0).days)


def plan_vs_actual(
    retirement: Any,
    per_month: Mapping[Month, Mapping[str, Decimal]],
    outlook: Any,
    today: date,
    *,
    years_ahead: int = 5,
    months_back: int = 36,
) -> PlanVsActual:
    """``per_month``: money in by month and kind; ``outlook``: ``finance_core`` Outlook for
    the plan being shown (its nominal projections continue the line from today)."""
    r = retirement
    now = Month.of(today)
    history = {Month.of(d): v for d, v in r.actual_history}
    history[now] = r.invested  # today's value, from the accounts themselves
    seen = list(history) + [m for m, k in per_month.items() if any(k.values())]
    earliest = now.shift(-months_back)
    start = max(min(seen), earliest)
    if Month(start.year, 1) >= earliest:
        start = Month(start.year, 1)  # whole years, so each year's total sits over its bars
    n_past = (now.year - start.year) * 12 + now.month - start.month
    months = tuple(start.shift(i) for i in range(n_past + years_ahead * 12 + 1))
    today_i = n_past

    actual: list[Decimal | None] = []
    for i, m in enumerate(months):
        actual.append(history.get(m) if i <= today_i else None)

    def path(p: Projection) -> tuple[Decimal | None, ...]:
        return tuple(
            None if i < today_i else p.nominal[min(i - today_i, len(p.nominal) - 1)]
            for i in range(len(months))
        )

    plan_pts = [(d, p) for d, _a, p in r.plan_points if p is not None]
    plan: list[Decimal | None] = []
    for m in months:
        plan.append(_between(plan_pts, m.last_day) if plan_pts else None)

    money_in: list[MonthIn | None] = []
    for i, m in enumerate(months):
        kinds = per_month.get(m)
        if i > today_i or not kinds or not any(kinds.values()):
            money_in.append(None)
            continue
        money_in.append(MonthIn(m, *split_month(kinds)))

    years: list[YearIn] = []
    for y in sorted({m.year for m in months[: today_i + 1]}):
        idx = [i for i, m in enumerate(months[: today_i + 1]) if m.year == y]
        total = sum((x.total for i in idx if (x := money_in[i]) is not None), ZERO)
        if total > 0:
            years.append(YearIn(y, total, y == today.year, idx[0], idx[-1]))

    top = max([v for v in actual if v is not None], default=r.invested)
    monthly = outlook.mid.monthly[1] if len(outlook.mid.monthly) > 1 else ZERO
    return PlanVsActual(
        months=months,
        actual=tuple(actual),
        mid=path(outlook.mid),
        low=path(outlook.low),
        high=path(outlook.high),
        plan=tuple(plan),
        today_index=today_i,
        money_in=tuple(money_in),
        years=tuple(years),
        milestone=milestone_above(top),
        yearly_in=(monthly * 12).quantize(Decimal(1)),
        rate=outlook.mid.rate,
    )


# -- savings rate -------------------------------------------------------------------------


@dataclass(frozen=True)
class SavingsRate:
    rate: Decimal
    year: int
    months: int  # months with pay that went into it


def savings_rate(
    money_months: Sequence[Any],
    today: date,
    money_in: Mapping[Month, Mapping[str, Decimal]] | None = None,
) -> SavingsRate | None:
    """Invested (with the match) as a share of take-home pay plus what payroll put in, this
    year, counting only months where pay was seen (a month without pay would inflate it).
    ``money_in``: money in by month and kind (``retirement_view.money_in_by_month``), the
    invested figure Retirement, Finances and Money invested show; given, it's used here too."""
    now = Month.of(today)
    used = [
        m for m in money_months if m.month.year == today.year and m.month <= now and m.take_home > 0
    ]
    if not used:
        return None
    if money_in is not None:
        kinds = [money_in.get(m.month, {}) for m in used]
        invested = sum((sum(k.values(), ZERO) for k in kinds), ZERO)
        payroll = sum((k.get("401(k)", ZERO) + k.get("Employer match", ZERO) for k in kinds), ZERO)
    else:
        invested = sum((m.invested for m in used), ZERO)
        payroll = sum((m.invested - m.invested_outside_payroll for m in used), ZERO)
    base = sum((m.take_home for m in used), ZERO) + payroll
    return None if base <= 0 else SavingsRate(invested / base, today.year, len(used))


# -- the three scenarios ------------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    name: str
    rate: Decimal  # after inflation
    value: Decimal  # invested at the end, today's dollars
    income: Decimal  # a year, at a 4% withdrawal
    path: tuple[Decimal, ...]  # one point a year, today first
    reach_years: int | None  # years until 25x spending (None: not within 60 years)


@dataclass(frozen=True)
class Scenarios:
    years: int
    age_now: int | None
    enough: Decimal
    multiple: Decimal
    scenarios: tuple[Scenario, ...]

    def reach_text(self, s: Scenario, today: date) -> str:
        if s.reach_years is None:
            return "not within 60 years"
        if self.age_now is not None:
            return f"age {self.age_now + s.reach_years}"
        return f"in {today.year + s.reach_years}"


def scenarios(
    retirement: Any,
    invested: Decimal,
    monthly: Decimal,
    spending: Decimal,
    years: int,
    *,
    invest_freed: bool = False,
    partner_monthly: Decimal = ZERO,
) -> Scenarios:
    """Cautious, middle and strong growth after inflation, so every figure is in today's
    dollars. The same extras as the rest of Retirement (college, childcare, partner)."""
    real = replace(retirement, invested=invested, inflation=ZERO)
    out = []
    for name, rate in SCENARIO_RATES:
        o = real.outlook(
            rate, monthly, spending, invest_freed=invest_freed, partner_monthly=partner_monthly
        )
        series = o.mid.real
        pts = tuple(series[min(len(series) - 1, y * 12)] for y in range(years + 1))
        reach = o.reach_mid
        out.append(
            Scenario(
                name,
                rate,
                pts[-1],
                (pts[-1] * WITHDRAWAL).quantize(Decimal(1)),
                pts,
                None if reach is None else -(-reach // 12),
            )
        )
    return Scenarios(
        years,
        retirement.age,
        spending * retirement.enough_multiple,
        retirement.enough_multiple,
        tuple(out),
    )


def default_years(age: int | None) -> int:
    """Years from now the outlook looks at first: to age 60, between 10 and 40 years."""
    return 25 if age is None else max(10, min(40, 60 - age))


# -- tax treatment and what it's invested in ----------------------------------------------


@dataclass(frozen=True)
class ShareRow:
    key: str  # a stable key the UI colours by
    label: str
    value: Decimal

    def share(self, total: Decimal) -> Decimal:
        return self.value / total if total > 0 else ZERO


TAX_ROWS = (
    ("roth", "Roth (tax-free later)"),
    ("tax_deferred", "Pre-tax (taxed when taken out)"),
    ("hsa", "Health savings (HSA)"),
    ("taxable", "Taxable brokerage"),
)


def invested_positions(positions: Sequence[Any]) -> list[Any]:
    """The holdings "Invested for the future" adds up: every investment row except 529s
    (for college) and accounts left out of net worth. Accounts that only share a balance
    are one row each."""
    return [
        p
        for p in positions
        if p.account.tax_treatment.value != "education" and p.account.include_in_net_worth
    ]


def by_tax_treatment(positions: Sequence[Any]) -> list[ShareRow]:
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in positions:
        key = p.account.tax_treatment.value
        sums[key if key in dict(TAX_ROWS) else "other"] += p.value
    rows = [ShareRow(k, name, sums[k]) for k, name in TAX_ROWS if sums.get(k, ZERO) > 0]
    if sums.get("other", ZERO) > 0:
        rows.append(ShareRow("other", "Other", sums["other"]))
    return rows


ASSET_ROWS = (
    ("us", "US stocks"),
    ("intl", "International stocks"),
    ("mixed", "Target-date funds (stocks and bonds)"),
    ("single", "Single company stocks"),
    ("bonds", "Bonds"),
    ("cash", "Cash"),
    ("other", "Other funds"),
    ("unlisted", "Not known (no holdings listed)"),
)
_INTL = ("international", "intl", "ex-us", "ex us", "emerging", "developed", "foreign", "world ex")
_US = (
    "total stock",
    "total market",
    "s&p",
    "500",
    "u.s.",
    "us ",
    "nasdaq",
    "russell",
    "large cap",
    "large-cap",
    "mid cap",
    "mid-cap",
    "small cap",
    "small-cap",
    "extended market",
    "dow ",
)
_BONDS = ("bond", "treasury", "fixed income", "income fund", "tips")


def asset_class(security: Any) -> str:
    """Which row a holding goes in, from its type and name. A fund Pyggy can't place from its
    name goes in "Other funds" rather than being guessed."""
    name = f" {security.name.lower()} "
    kind = (security.type or "").replace("_", " ").lower()
    if kind == "balance":
        return "unlisted"
    if kind == "cash" or security.is_cash_equivalent or "money market" in name:
        return "cash"
    if kind == "fixed income" or any(w in name for w in _BONDS):
        return "bonds"
    if "target" in name and any(ch.isdigit() for ch in name):
        return "mixed"
    if any(w in name for w in _INTL):
        return "intl"
    if any(w in name for w in _US):
        return "us"
    if kind == "equity":
        return "single"
    return "other"


def by_asset(positions: Sequence[Any]) -> list[ShareRow]:
    """What the invested accounts hold, by kind of fund."""
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in positions:
        sums[asset_class(p.security)] += p.value
    return [ShareRow(k, name, sums[k]) for k, name in ASSET_ROWS if sums.get(k, ZERO) > 0]


# -- peers --------------------------------------------------------------------------------


@dataclass(frozen=True)
class PeerTick:
    label: str
    value: Decimal


@dataclass(frozen=True)
class PeerCompare:
    title: str
    value: Decimal
    ticks: tuple[PeerTick, ...]
    verdict: str  # "In the top 10%", "Above the median"...
    above_median: bool
    percentile_text: str  # "about the 84th percentile"


@dataclass(frozen=True)
class Peers:
    rows: tuple[PeerCompare, ...]
    times_median: Decimal | None
    median: Decimal | None
    band: str
    at_milestone: tuple[Decimal, str] | None  # ($1M, "above the 95th percentile")
    survey_year: int


def _band_name(label: str) -> str:
    if label.startswith("<"):
        return f"households under {label[1:]}"
    if label.endswith("+"):
        return f"households {label[:-1]} and older"
    return "households " + label.replace("-", "–")


def _verdict(value: Decimal, pct: Mapping[int, Decimal]) -> str:
    if value >= pct[90]:
        return "In the top 10%"
    if value >= pct[75]:
        return "Above the 75th percentile"
    if value >= pct[50]:
        return "Above the median"
    if value >= pct[25]:
        return "Above the 25th percentile"
    return "Below the 25th percentile"


def peers(net_worth: Decimal, age: int | None, data: ScfPeers | None) -> Peers | None:
    """Net worth against households by age (the Federal Reserve's Survey of Consumer
    Finances): your age group and the one a decade older. Nothing else is compared, because
    Pyggy has no other survey data to compare with."""
    if data is None or age is None:
        return None
    labels = list(data.groups)
    band = age_band(age)
    chosen = [band]
    if band in labels and labels.index(band) + 1 < len(labels):
        chosen.append(labels[labels.index(band) + 1])
    rows = []
    for i, label in enumerate(chosen):
        g = data.groups[label]
        pct = g.percentiles
        _p, text = percentile_rank(net_worth, g)
        title = f"Net worth vs. {_band_name(label)}" + (" (a decade older)" if i == 1 else "")
        ticks = (
            PeerTick("25th percentile", pct[25]),
            PeerTick("Median", pct[50]),
            PeerTick("75th percentile", pct[75]),
            PeerTick("Top 10%", pct[90]),
        )
        rows.append(
            PeerCompare(
                title, net_worth, ticks, _verdict(net_worth, pct), net_worth >= pct[50], text
            )
        )
    g = data.groups[band]
    median = g.percentiles[50]
    milestone = milestone_above(max(net_worth, ZERO))
    _p, at = percentile_rank(milestone, g)
    return Peers(
        tuple(rows),
        (net_worth / median) if median > 0 else None,
        median,
        _band_name(band),
        (milestone, at),
        data.survey_year,
    )


def log_position(value: Decimal, low: Decimal, high: Decimal) -> float:
    """Where ``value`` sits from 0 to 1 on a log scale between ``low`` and ``high`` (very
    different amounts fit on one line). Values at or below ``low`` sit at 0."""
    import math

    lo, hi = float(max(low, Decimal(1))), float(max(high, low + 1))
    v = float(value)
    if v <= lo:
        return 0.0
    return min(1.0, math.log(v / lo) / math.log(hi / lo))


def peer_scale(row: PeerCompare) -> tuple[Decimal, Decimal]:
    """A log scale that fits the ticks and the value with some room either side."""
    lowest = min(t.value for t in row.ticks if t.value > 0)
    top = max([t.value for t in row.ticks] + [row.value])
    return max(Decimal(1000), lowest / 3), top * Decimal("1.4")

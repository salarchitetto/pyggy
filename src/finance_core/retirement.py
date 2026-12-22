"""Retirement projections: month by month, nominal and in today's dollars.

- Growth is an annual rate applied monthly. New money is added each month and rises with
  inflation once a year, so the user's effort stays constant in today's dollars.
- "Enough" is 25 x yearly spending in retirement (decision 15).
- Everything here is an estimate; callers label it so.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

ZERO = Decimal(0)
ENOUGH_MULTIPLE = Decimal(25)
LOW_RATE, HIGH_RATE = Decimal("0.05"), Decimal("0.09")


@dataclass(frozen=True, slots=True)
class LumpSum:
    """A one-off change to invested money, e.g. a down payment (negative) at a month index."""

    month: int
    amount: Decimal


@dataclass(frozen=True)
class Projection:
    rate: Decimal
    inflation: Decimal
    nominal: tuple[Decimal, ...]  # balance at the end of each month (index 0 = today)
    real: tuple[Decimal, ...]  # same, in today's dollars
    new_money: tuple[Decimal, ...]  # cumulative contributions (nominal) by month
    monthly: tuple[Decimal, ...] = field(default_factory=tuple)  # contribution per month

    def month_reaching(self, target_real: Decimal) -> int | None:
        for i, value in enumerate(self.real):
            if value >= target_real:
                return i
        return None


def project(
    start: Decimal,
    monthly: Decimal,
    rate: Decimal,
    inflation: Decimal,
    months: int,
    lumps: Sequence[LumpSum] = (),
    extra: Sequence[tuple[int, Decimal]] = (),
) -> Projection:
    """``extra``: (from month, amount a month) added on top of ``monthly`` from that month,
    e.g. childcare money invested once it ends (only when the person ticks it)."""
    growth = (1 + float(rate)) ** (1 / 12) - 1
    infl = 1 + float(inflation)
    balance = float(start)
    contributed = 0.0
    nominal, real, new_money, per_month = [start], [start], [ZERO], [ZERO]
    lump_at: dict[int, float] = {}
    for lump in lumps:
        lump_at[lump.month] = lump_at.get(lump.month, 0.0) + float(lump.amount)
    for m in range(1, months + 1):
        base = float(monthly) + sum(float(a) for start_m, a in extra if m >= start_m)
        contribution = base * infl ** ((m - 1) // 12)
        balance = balance * (1 + growth) + contribution + lump_at.get(m, 0.0)
        contributed += contribution
        nominal.append(Decimal(str(round(balance, 2))))
        real.append(Decimal(str(round(balance / infl ** (m / 12), 2))))
        new_money.append(Decimal(str(round(contributed, 2))))
        per_month.append(Decimal(str(round(contribution, 2))))
    return Projection(
        rate, inflation, tuple(nominal), tuple(real), tuple(new_money), tuple(per_month)
    )


def enough_target(yearly_spending: Decimal, multiple: Decimal = ENOUGH_MULTIPLE) -> Decimal:
    return yearly_spending * multiple


def month_to_date(start: date, months: int) -> date:
    year, month = divmod(start.month - 1 + months, 12)
    return date(start.year + year, month + 1, 1)


@dataclass(frozen=True)
class Outlook:
    invested: Decimal
    enough: Decimal
    progress: Decimal  # invested / enough
    reach_mid: int | None  # months from now at the chosen rate
    reach_low: int | None  # at 5%
    reach_high: int | None  # at 9%
    mid: Projection
    low: Projection
    high: Projection


def outlook(
    invested: Decimal,
    monthly: Decimal,
    yearly_spending: Decimal,
    rate: Decimal,
    inflation: Decimal,
    months: int = 720,
    lumps: Sequence[LumpSum] = (),
    multiple: Decimal = ENOUGH_MULTIPLE,
    extra: Sequence[tuple[int, Decimal]] = (),
) -> Outlook:
    enough = enough_target(yearly_spending, multiple)
    mid = project(invested, monthly, rate, inflation, months, lumps, extra)
    low = project(invested, monthly, LOW_RATE, inflation, months, lumps, extra)
    high = project(invested, monthly, HIGH_RATE, inflation, months, lumps, extra)
    return Outlook(
        invested=invested,
        enough=enough,
        progress=(invested / enough) if enough > 0 else ZERO,
        reach_mid=mid.month_reaching(enough),
        reach_low=low.month_reaching(enough),
        reach_high=high.month_reaching(enough),
        mid=mid,
        low=low,
        high=high,
    )


def milestone_years(
    projections: Sequence[Projection],
    amounts: Sequence[Decimal],
    today: date,
) -> list[list[int | None]]:
    """For each amount, the year each projection first passes it (today's dollars)."""
    rows = []
    for amount in amounts:
        row = []
        for proj in projections:
            month = proj.month_reaching(amount)
            row.append(None if month is None else month_to_date(today, month).year)
        rows.append(row)
    return rows


def default_milestones(invested: Decimal, enough: Decimal) -> list[Decimal]:
    """Round amounts above today's balance, then "enough" itself."""
    ladder = [
        Decimal(x)
        for x in (
            100_000,
            250_000,
            500_000,
            750_000,
            1_000_000,
            1_500_000,
            2_000_000,
            3_000_000,
            5_000_000,
        )
    ]
    chosen = [a for a in ladder if invested < a < enough][:4]
    return [*chosen, enough]


def investing_rate(invested: Decimal, k401: Decimal, take_home: Decimal) -> Decimal | None:
    """Share of pay invested: (invested from checking + 401(k)) / (take-home + 401(k)).

    This is the design's "Savings rate" tile on Retirement ("You're investing X of your
    pay"), which counts only money that went into investments.
    """
    base = take_home + k401
    return None if base <= 0 else (invested + k401) / base

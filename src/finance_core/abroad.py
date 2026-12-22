"""Retiring somewhere else (canvas note "When can you quit", Other countries).

Cost there   = yearly spending x the country's cost of living against the US, plus the
               extra for insurance and trips home.
Enough there = "enough multiple" x that cost, or the multiple x the income the country asks
               you to prove, whichever is more; never less than a required deposit.
Never "Now" if the country's age rule isn't met, it needs a pension, or it has no route.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finance_core.retirement import month_to_date, project

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class CountryRule:
    name: str
    cost_index: Decimal  # US = 100
    income_year: Decimal = ZERO  # income the country asks you to prove, USD a year
    deposit: Decimal = ZERO  # money it asks you to hold, USD
    min_age: int = 0
    needs_pension: bool = False
    available: bool = True
    route: str = ""
    local: str = ""


@dataclass(frozen=True, slots=True)
class CountryOutcome:
    rule: CountryRule
    cost_year: Decimal
    enough: Decimal
    month: int | None  # months from today until invested money reaches "enough there"
    go: date | None  # when you could go (age rule applied); None if never / not allowed
    now: bool
    blocked: str  # "" or why it can't be a date: "Needs a pension", "No retiree visa"


def country_outcome(
    rule: CountryRule,
    *,
    today: date,
    invested: Decimal,
    monthly: Decimal,
    growth: Decimal,
    inflation: Decimal,
    spending_year: Decimal,
    extra_year: Decimal,
    multiple: Decimal,
    age: int | None,
    months: int = 720,
) -> CountryOutcome:
    cost = spending_year * rule.cost_index / 100 + extra_year
    enough = max(cost * multiple, rule.income_year * multiple, rule.deposit)
    path = project(invested, monthly, growth, inflation, months)
    month = path.month_reaching(enough)
    blocked = ""
    if not rule.available:
        blocked = "No retiree visa"
    elif rule.needs_pension:
        blocked = "Needs a pension"
    go: date | None = None
    if not blocked and month is not None:
        go = month_to_date(today, month)
        if age is not None and rule.min_age > age:
            old_enough = date(today.year + rule.min_age - age, today.month, 1)
            go = max(go, old_enough)
    now = not blocked and month == 0 and (age is None or age >= rule.min_age)
    return CountryOutcome(rule, cost, enough, month, go, now, blocked)

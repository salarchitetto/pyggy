"""Paycheck contributions that never pass through checking: 401(k), match, HSA."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finance_core.dates import Month, PayFrequency, pay_dates
from finance_core.models import Owner

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class PayrollConfig:
    """What the user entered for one job.

    Contribution amounts are per paycheck, in dollars. The employer match is
    ``match_rate`` x the employee's 401(k) contributions, up to ``match_cap_pct`` of gross
    pay per paycheck. Example: 50% of contributions up to 6% of pay is
    ``match_rate=0.5, match_cap_pct=0.06``.
    """

    owner: Owner
    frequency: PayFrequency
    anchor_payday: date
    gross_per_paycheck: Decimal
    employee_pretax: Decimal = ZERO
    employee_roth: Decimal = ZERO
    hsa_payroll: Decimal = ZERO
    match_rate: Decimal = ZERO
    match_cap_pct: Decimal = ZERO
    annual_employee_limit: Decimal | None = None  # IRS 402(g) limit for that year, if known
    start: date | None = None
    end: date | None = None


@dataclass(frozen=True, slots=True)
class PaycheckContribution:
    payday: date
    owner: Owner
    gross: Decimal
    employee_pretax: Decimal
    employee_roth: Decimal
    hsa: Decimal
    employer_match: Decimal

    @property
    def total(self) -> Decimal:
        return self.employee_pretax + self.employee_roth + self.hsa + self.employer_match


def contributions(config: PayrollConfig, start: date, end: date) -> list[PaycheckContribution]:
    """Each paycheck's contributions between ``start`` and ``end``.

    Once the year's employee contributions reach ``annual_employee_limit``, they stop until
    January, and the match stops with them. True-up matches are not modelled.
    """
    lo = max(start, config.start) if config.start else start
    hi = min(end, config.end) if config.end else end
    days = pay_dates(config.frequency, config.anchor_payday, lo, hi)
    if not days:
        return []

    # Count contributions from Jan 1 of the first year, so the limit is right mid-year.
    year_start = date(days[0].year, 1, 1)
    first = max(year_start, config.start) if config.start else year_start
    all_days = pay_dates(config.frequency, config.anchor_payday, first, hi)
    used: dict[int, Decimal] = defaultdict(lambda: ZERO)
    result: list[PaycheckContribution] = []
    for payday in all_days:
        pretax, roth = config.employee_pretax, config.employee_roth
        if config.annual_employee_limit is not None:
            room = max(config.annual_employee_limit - used[payday.year], ZERO)
            wanted = pretax + roth
            if wanted > room:
                scale = room / wanted if wanted else ZERO
                pretax, roth = pretax * scale, roth * scale
        used[payday.year] += pretax + roth
        cap = config.gross_per_paycheck * config.match_cap_pct
        match = min(pretax + roth, cap) * config.match_rate
        if payday >= lo:
            result.append(
                PaycheckContribution(
                    payday,
                    config.owner,
                    config.gross_per_paycheck,
                    pretax,
                    roth,
                    config.hsa_payroll,
                    match,
                )
            )
    return result


def by_month(items: Iterable[PaycheckContribution]) -> dict[Month, list[PaycheckContribution]]:
    grouped: dict[Month, list[PaycheckContribution]] = defaultdict(list)
    for item in items:
        grouped[Month.of(item.payday)].append(item)
    return dict(grouped)

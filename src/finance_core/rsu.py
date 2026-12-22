"""RSU what-if: value a grant at a hypothetical price. Not counted in net worth (decision 27).

Vesting RSUs are taxed as ordinary income at vest. The estimate uses the marginal federal
rate for the user's income and filing status plus a state rate the user enters (and,
optionally, payroll taxes). Withholding (often 22% federal) can differ from what's owed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from finance_core.tax import FilingStatus, TaxYear, marginal_rate

ZERO = Decimal(0)
MEDICARE = Decimal("0.0145")


@dataclass(frozen=True)
class VestYear:
    year: int
    shares: Decimal
    vested: bool


@dataclass(frozen=True)
class RsuGrant:
    total_shares: Decimal
    schedule: tuple[VestYear, ...]
    shares_outstanding: Decimal | None = None  # for the implied company value

    @property
    def vested_shares(self) -> Decimal:
        return sum((v.shares for v in self.schedule if v.vested), ZERO)

    @property
    def unvested_shares(self) -> Decimal:
        return sum((v.shares for v in self.schedule if not v.vested), ZERO)


def even_schedule(total: Decimal, first_year: int, years: int, vested_years: int) -> RsuGrant:
    each = total / years
    return RsuGrant(
        total, tuple(VestYear(first_year + i, each, i < vested_years) for i in range(years))
    )


def rsu_tax_rate(
    ordinary_taxable_income: Decimal,
    status: FilingStatus,
    ty: TaxYear,
    state_rate: Decimal = ZERO,
    include_medicare: bool = True,
) -> Decimal:
    rate = marginal_rate(ordinary_taxable_income, status, ty) + state_rate
    return rate + (MEDICARE if include_medicare else ZERO)


@dataclass(frozen=True)
class RsuValue:
    price: Decimal
    tax_rate: Decimal
    unvested_before_tax: Decimal
    unvested_after_tax: Decimal
    company_value: Decimal | None
    rows: tuple[tuple[VestYear, Decimal, Decimal], ...]  # (year, before tax, after tax)


def value_grant(grant: RsuGrant, price: Decimal, tax_rate: Decimal) -> RsuValue:
    rows = tuple((v, v.shares * price, v.shares * price * (1 - tax_rate)) for v in grant.schedule)
    before = sum((b for v, b, _a in rows if not v.vested), ZERO)
    return RsuValue(
        price=price,
        tax_rate=tax_rate,
        unvested_before_tax=before,
        unvested_after_tax=before * (1 - tax_rate),
        company_value=price * grant.shares_outstanding if grant.shares_outstanding else None,
        rows=rows,
    )


def multiples(
    price: Decimal,
    factors: Sequence[Decimal] = (Decimal("0.5"), Decimal(1), Decimal(2), Decimal(3)),
) -> list[tuple[Decimal, Decimal]]:
    return [(f, price * f) for f in factors]

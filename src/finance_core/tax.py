"""Federal income tax arithmetic from IRS reference data. Pure functions, no I/O.

Covers ordinary income brackets, long-term capital gains stacked on top of ordinary
income, and filing status from a marriage date. It is not a tax-preparation engine: no
credits, AMT, phase-outs or state tax. Results are labelled estimates by callers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

ZERO = Decimal(0)


class FilingStatus(StrEnum):
    SINGLE = "single"
    MFJ = "mfj"
    HOH = "hoh"
    MFS = "mfs"


@dataclass(frozen=True, slots=True)
class Bracket:
    rate: Decimal
    over: Decimal  # applies to taxable income above this amount


@dataclass(frozen=True, slots=True)
class TaxYear:
    year: int
    standard_deduction: Mapping[FilingStatus, Decimal]
    brackets: Mapping[FilingStatus, tuple[Bracket, ...]]
    ltcg_zero_max: Mapping[FilingStatus, Decimal]
    ltcg_fifteen_max: Mapping[FilingStatus, Decimal]
    niit_threshold: Mapping[FilingStatus, Decimal]
    k401_deferral: Decimal
    k401_catch_up_50: Decimal
    k401_catch_up_60_63: Decimal
    k401_annual_additions: Decimal
    ira_limit: Decimal
    ira_catch_up_50: Decimal
    hsa_self_only: Decimal
    hsa_family: Decimal
    hsa_catch_up_55: Decimal
    sources: tuple[str, ...]
    retrieved: str


def parse_tax_year(data: Mapping[str, Any]) -> TaxYear:
    """Build a ``TaxYear`` from a reference-data JSON object (see reference_data/tax)."""

    def by_status(raw: Mapping[str, Any]) -> dict[FilingStatus, Any]:
        statuses = {s.value for s in FilingStatus}
        return {FilingStatus(k): v for k, v in raw.items() if k in statuses}

    brackets = {
        status: tuple(Bracket(Decimal(rate), Decimal(over)) for rate, over in rows)
        for status, rows in by_status(data["ordinary_brackets"]).items()
    }
    for status, rows in brackets.items():
        if [b.over for b in rows] != sorted(b.over for b in rows) or rows[0].over != 0:
            raise ValueError(f"{data['tax_year']} {status}: brackets must start at 0 and rise")
    ltcg = by_status(data["ltcg_breakpoints"])
    k401, ira, hsa = data["retirement_401k"], data["ira"], data["hsa"]
    return TaxYear(
        year=int(data["tax_year"]),
        standard_deduction={
            s: Decimal(v) for s, v in by_status(data["standard_deduction"]).items()
        },
        brackets=brackets,
        ltcg_zero_max={s: Decimal(v[0]) for s, v in ltcg.items()},
        ltcg_fifteen_max={s: Decimal(v[1]) for s, v in ltcg.items()},
        niit_threshold={s: Decimal(v) for s, v in by_status(data["niit_thresholds"]).items()},
        k401_deferral=Decimal(k401["elective_deferral"]),
        k401_catch_up_50=Decimal(k401["catch_up_50"]),
        k401_catch_up_60_63=Decimal(k401["catch_up_60_63"]),
        k401_annual_additions=Decimal(k401["annual_additions_415c"]),
        ira_limit=Decimal(ira["limit"]),
        ira_catch_up_50=Decimal(ira["catch_up_50"]),
        hsa_self_only=Decimal(hsa["self_only"]),
        hsa_family=Decimal(hsa["family"]),
        hsa_catch_up_55=Decimal(hsa["catch_up_55"]),
        sources=tuple(s["name"] for s in data["sources"]),
        retrieved=str(data["retrieved"]),
    )


@dataclass(frozen=True, slots=True)
class YearChoice:
    tax_year: TaxYear
    requested: int
    is_estimate: bool  # True when the requested year's figures aren't published yet

    @property
    def note(self) -> str:
        if not self.is_estimate:
            return f"IRS figures for {self.requested}."
        return (
            f"IRS figures for {self.requested} aren't published yet; using "
            f"{self.tax_year.year} figures."
        )


def choose_year(years: Mapping[int, TaxYear], requested: int) -> YearChoice:
    """The requested year, or the nearest earlier/later one available (labelled estimate)."""
    if not years:
        raise ValueError("no tax years loaded")
    if requested in years:
        return YearChoice(years[requested], requested, False)
    earlier = [y for y in years if y < requested]
    chosen = max(earlier) if earlier else min(years)
    return YearChoice(years[chosen], requested, True)


def ordinary_tax(taxable_income: Decimal, status: FilingStatus, ty: TaxYear) -> Decimal:
    """Tax on ordinary taxable income (after deductions), from the bracket schedule."""
    income = max(taxable_income, ZERO)
    rows = ty.brackets[status]
    tax = ZERO
    for i, bracket in enumerate(rows):
        top = rows[i + 1].over if i + 1 < len(rows) else None
        if income <= bracket.over:
            break
        portion = (min(income, top) if top is not None else income) - bracket.over
        tax += portion * bracket.rate
    return tax


def marginal_rate(taxable_income: Decimal, status: FilingStatus, ty: TaxYear) -> Decimal:
    rate = ty.brackets[status][0].rate
    for bracket in ty.brackets[status]:
        if taxable_income > bracket.over:
            rate = bracket.rate
    return rate


def ltcg_tax(
    ordinary_taxable: Decimal,
    gains: Decimal,
    status: FilingStatus,
    ty: TaxYear,
) -> Decimal:
    """Federal tax on long-term gains, stacked on top of ordinary taxable income.

    0% up to the zero-rate amount, 15% up to the 15%-rate amount, 20% above. The 3.8%
    net investment income tax is not included (see ``niit``).
    """
    if gains <= 0:
        return ZERO
    base = max(ordinary_taxable, ZERO)
    top = base + gains
    zero_max, fifteen_max = ty.ltcg_zero_max[status], ty.ltcg_fifteen_max[status]

    def overlap(lo: Decimal, hi: Decimal) -> Decimal:
        return max(min(top, hi) - max(base, lo), ZERO)

    big = Decimal("1e15")
    return overlap(zero_max, fifteen_max) * Decimal("0.15") + overlap(fifteen_max, big) * Decimal(
        "0.20"
    )


def niit(magi: Decimal, investment_income: Decimal, status: FilingStatus, ty: TaxYear) -> Decimal:
    """3.8% on the lesser of investment income and MAGI above the (unindexed) threshold."""
    excess = max(magi - ty.niit_threshold[status], ZERO)
    return min(excess, max(investment_income, ZERO)) * Decimal("0.038")


def filing_status_for_year(
    year: int,
    *,
    married_on: date | None,
    single_status: FilingStatus = FilingStatus.SINGLE,
    married_status: FilingStatus = FilingStatus.MFJ,
) -> FilingStatus:
    """Marital status on Dec 31 decides the whole year's status (decision 26)."""
    if married_on is not None and married_on <= date(year, 12, 31):
        return married_status
    return single_status


def k401_employee_limit(ty: TaxYear, age_at_year_end: int) -> Decimal:
    """Elective deferral limit including the catch-up that applies at this age."""
    if 60 <= age_at_year_end <= 63:
        return ty.k401_deferral + ty.k401_catch_up_60_63
    if age_at_year_end >= 50:
        return ty.k401_deferral + ty.k401_catch_up_50
    return ty.k401_deferral

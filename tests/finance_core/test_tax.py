"""Tax arithmetic checked against the base amounts printed in the IRS Rev. Procs."""

from datetime import date
from decimal import Decimal

import pytest

from finance_core.tax import (
    FilingStatus,
    choose_year,
    filing_status_for_year,
    k401_employee_limit,
    ltcg_tax,
    marginal_rate,
    niit,
    ordinary_tax,
)
from pyggy.reference import tax_years

FS = FilingStatus
YEARS = tax_years()

# "The tax is $X plus ..." amounts printed in each Rev. Proc. at the bracket thresholds.
PRINTED = {
    (2025, FS.SINGLE): {
        11925: "1192.50",
        48475: "5578.50",
        103350: "17651",
        197300: "40199",
        250525: "57231",
        626350: "188769.75",
    },
    (2025, FS.HOH): {
        17000: "1700",
        64850: "7442",
        103350: "15912",
        197300: "38460",
        250500: "55484",
        626350: "187031.50",
    },
    (2026, FS.MFJ): {
        24800: "2480",
        100800: "11600",
        211400: "35932",
        403550: "82048",
        512450: "116896",
        768700: "206583.50",
    },
    (2026, FS.SINGLE): {640600: "192979.25"},
    (2026, FS.MFS): {384350: "103291.75"},
    (2027, FS.MFJ): {104050: "11974", 529100: "120698", 793650: "213290.50"},
    (2027, FS.HOH): {661350: "197360"},
    (2027, FS.SINGLE): {661375: "199237.75"},
}


def test_years_loaded():
    assert {2025, 2026, 2027} <= set(YEARS)


@pytest.mark.parametrize(("key", "amounts"), list(PRINTED.items()))
def test_bracket_math_matches_irs_tables(key, amounts):
    year, status = key
    for income, expected in amounts.items():
        assert ordinary_tax(Decimal(income), status, YEARS[year]) == Decimal(expected), income


def test_ordinary_tax_examples():
    ty = YEARS[2026]
    # 5,800 + 22% of (100,000 - 50,400)
    assert ordinary_tax(Decimal(100000), FS.SINGLE, ty) == Decimal("16712.00")
    assert ordinary_tax(Decimal(-5), FS.SINGLE, ty) == 0
    assert marginal_rate(Decimal(100000), FS.SINGLE, ty) == Decimal("0.22")
    assert marginal_rate(Decimal(0), FS.SINGLE, ty) == Decimal("0.10")


def test_ltcg_stacks_on_ordinary_income():
    ty = YEARS[2026]  # MFJ: 0% up to 98,900; 15% up to 613,700
    assert ltcg_tax(Decimal(50000), Decimal(40000), FS.MFJ, ty) == 0
    # 8,900 at 0%, 11,100 at 15%
    assert ltcg_tax(Decimal(90000), Decimal(20000), FS.MFJ, ty) == Decimal("1665.00")
    # all above 613,700 -> 20%
    assert ltcg_tax(Decimal(700000), Decimal(10000), FS.MFJ, ty) == Decimal("2000.00")
    assert ltcg_tax(Decimal(1), Decimal(-5), FS.MFJ, ty) == 0


def test_niit():
    ty = YEARS[2026]
    assert niit(Decimal(260000), Decimal(30000), FS.MFJ, ty) == Decimal("380.000")
    assert niit(Decimal(150000), Decimal(30000), FS.SINGLE, ty) == 0


def test_filing_status_follows_december_31():
    assert filing_status_for_year(2027, married_on=date(2027, 12, 31)) is FS.MFJ
    assert filing_status_for_year(2027, married_on=date(2028, 1, 1)) is FS.SINGLE
    assert filing_status_for_year(2027, married_on=None) is FS.SINGLE


def test_401k_limits_by_age():
    ty = YEARS[2027]
    assert k401_employee_limit(ty, 40) == Decimal(25500)
    assert k401_employee_limit(ty, 55) == Decimal(34000)
    assert k401_employee_limit(ty, 61) == Decimal(37250)
    assert k401_employee_limit(ty, 64) == Decimal(34000)


def test_choose_year_falls_back_with_label():
    exact = choose_year(YEARS, 2026)
    assert not exact.is_estimate
    later = choose_year(YEARS, 2030)
    assert later.is_estimate and later.tax_year.year == max(YEARS)
    assert "aren't published yet" in later.note

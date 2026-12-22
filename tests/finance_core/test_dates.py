from datetime import date

import pytest

from finance_core.dates import Month, PayFrequency, month_range, pay_dates


def test_month_shift_and_bounds():
    assert Month(2026, 12).shift(1) == Month(2027, 1)
    assert Month(2026, 1).shift(-1) == Month(2025, 12)
    assert Month(2024, 2).last_day == date(2024, 2, 29)
    assert date(2026, 3, 9) in Month(2026, 3)
    with pytest.raises(ValueError):
        Month(2026, 13)


def test_month_range_inclusive():
    assert [str(m) for m in month_range(Month(2026, 11), Month(2027, 1))] == [
        "2026-11",
        "2026-12",
        "2027-01",
    ]


def test_biweekly_from_anchor():
    days = pay_dates(PayFrequency.BIWEEKLY, date(2026, 1, 2), date(2026, 1, 1), date(2026, 2, 1))
    assert days == [date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)]


def test_biweekly_anchor_after_start():
    days = pay_dates(PayFrequency.BIWEEKLY, date(2026, 6, 5), date(2026, 1, 1), date(2026, 1, 31))
    assert days == [date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30)]  # 154 days = 11 x 14


def test_semimonthly_and_monthly():
    semi = pay_dates(
        PayFrequency.SEMIMONTHLY, date(2026, 1, 15), date(2026, 2, 1), date(2026, 2, 28)
    )
    assert semi == [date(2026, 2, 15), date(2026, 2, 28)]
    monthly = pay_dates(
        PayFrequency.MONTHLY, date(2026, 1, 31), date(2026, 1, 1), date(2026, 3, 31)
    )
    assert monthly == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]

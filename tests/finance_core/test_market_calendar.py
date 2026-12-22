from datetime import date

from finance_core.market_calendar import (
    early_closes,
    holidays,
    is_trading_day,
    last_trading_day,
    market_note,
)


def test_2026_holidays_match_the_exchange() -> None:
    h = holidays(2026)
    assert date(2026, 4, 3) in h  # Good Friday
    assert date(2026, 7, 3) in h  # July 4 is a Saturday: observed Friday
    assert date(2026, 11, 26) in h and date(2026, 12, 25) in h
    assert date(2026, 1, 19) in h and date(2026, 2, 16) in h and date(2026, 5, 25) in h


def test_saturday_new_year_is_not_made_up() -> None:
    assert date(2021, 12, 31) not in holidays(2022)
    assert is_trading_day(date(2021, 12, 31))


def test_early_closes_and_notes() -> None:
    e = early_closes(2026)
    assert date(2026, 11, 27) in e and date(2026, 12, 24) in e
    assert date(2026, 7, 3) not in e  # it's the observed holiday that year
    assert market_note(date(2026, 12, 24)) == "Markets close 1 pm"
    assert market_note(date(2026, 12, 25)) == "Markets closed, Christmas"
    assert market_note(date(2026, 12, 22)) == ""


def test_last_trading_day() -> None:
    assert last_trading_day(date(2026, 12, 27)) == date(2026, 12, 24)  # Sun -> Thu (Fri closed)
    assert last_trading_day(date(2026, 12, 22)) == date(2026, 12, 22)

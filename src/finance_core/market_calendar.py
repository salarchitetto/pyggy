"""US stock market (NYSE) trading days, holidays and early closes, from the exchange's rules.

Used for Today's "This week" calendar ("Markets closed", "Markets close 1 pm") and for the
last trading day. Pure date arithmetic: no network, no data files.
"""

from __future__ import annotations

from datetime import date, timedelta


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    lday = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lday) // 451
    month = (h + lday - 7 * m + 114) // 31
    return date(year, month, (h + lday - 7 * m + 114) % 31 + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date, *, new_year: bool = False) -> date | None:
    """Saturday holidays close the Friday before, Sunday ones the Monday after. A Saturday
    New Year's Day is not made up (the Friday is the last trading day of the year)."""
    if d.weekday() == 5:
        return None if new_year else d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def holidays(year: int) -> dict[date, str]:
    days: dict[date, str] = {}

    def add(d: date | None, name: str) -> None:
        if d is not None:
            days[d] = name

    add(_observed(date(year, 1, 1), new_year=True), "New Year’s Day")
    add(_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day")
    add(_nth_weekday(year, 2, 0, 3), "Presidents’ Day")
    add(_easter(year) - timedelta(days=2), "Good Friday")
    add(_last_weekday(year, 5, 0), "Memorial Day")
    if year >= 2022:
        add(_observed(date(year, 6, 19)), "Juneteenth")
    add(_observed(date(year, 7, 4)), "Independence Day")
    add(_nth_weekday(year, 9, 0, 1), "Labor Day")
    add(_nth_weekday(year, 11, 3, 4), "Thanksgiving")
    add(_observed(date(year, 12, 25)), "Christmas")
    return days


def early_closes(year: int) -> dict[date, str]:
    """Days the market closes at 1 pm Eastern."""
    out: dict[date, str] = {}
    july3 = date(year, 7, 3)
    if july3.weekday() < 5 and july3 not in holidays(year):
        out[july3] = "Before Independence Day"
    out[_nth_weekday(year, 11, 3, 4) + timedelta(days=1)] = "Day after Thanksgiving"
    eve = date(year, 12, 24)
    if eve.weekday() < 5 and eve not in holidays(year):
        out[eve] = "Christmas Eve"
    return out


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def last_trading_day(on_or_before: date) -> date:
    d = on_or_before
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def market_note(d: date) -> str:
    """What the calendar should say about the market on ``d``: "" on a normal day."""
    if d.weekday() >= 5:
        return ""
    name = holidays(d.year).get(d)
    if name:
        return f"Markets closed, {name}"
    if d in early_closes(d.year):
        return "Markets close 1 pm"
    return ""

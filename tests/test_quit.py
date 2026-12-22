from datetime import date
from decimal import Decimal

from pyggy.ui.pages.quit import last_friday, mondays_between, quit_line


def test_last_friday() -> None:
    assert last_friday(2046, 5) == date(2046, 5, 25)
    assert last_friday(2026, 12) == date(2026, 12, 25)


def test_mondays_between() -> None:
    assert mondays_between(date(2026, 12, 22), date(2026, 12, 28)) == 1  # Tue -> next Mon
    assert mondays_between(date(2026, 12, 21), date(2026, 12, 21)) == 0
    assert mondays_between(date(2026, 12, 21), date(2027, 1, 4)) == 2


def test_quit_line_templates() -> None:
    today = date(2026, 12, 22)
    assert quit_line(Decimal(1), None, True, False, today) == "Fuck it. You can quit today."
    assert quit_line(Decimal(1), None, True, True, today) == "That’s it. You can quit today."
    assert quit_line(Decimal("0.5"), None, True, False, today).startswith("Not at this pace.")
    assert quit_line(Decimal("0.5"), date(2046, 5, 1), True, False, today) == (
        "Fuck it. On Friday, May 25, 2046, you can quit."
    )
    assert quit_line(Decimal("0.5"), date(2046, 5, 1), False, False, today) == (
        "Not yet. At this pace, it’s May 2046."
    )

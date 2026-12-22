from datetime import UTC, datetime

from pyggy.viewmodels.greeting import date_line, greeting, hello, household_names


def test_date_line() -> None:
    assert date_line(datetime(2026, 12, 22, 9, tzinfo=UTC)) == "Tuesday, December 22, 2026"


def test_time_of_day() -> None:
    assert hello(datetime(2026, 1, 2, 7, tzinfo=UTC)) == "Good morning"
    assert hello(datetime(2026, 1, 2, 13, tzinfo=UTC)) == "Good afternoon"
    assert hello(datetime(2026, 1, 2, 19, tzinfo=UTC)) == "Good evening"
    assert hello(datetime(2026, 1, 2, 2, tzinfo=UTC)) == "Hello"


def test_names_from_profile() -> None:
    profile = {"name": "Jordan Lee", "partner": {"name": "Riley"}}
    assert household_names(profile) == ["Jordan", "Riley"]
    assert household_names({"name": "", "partner": None}) == []


def test_greetings() -> None:
    now = datetime(2026, 12, 22, 8, tzinfo=UTC)
    done = greeting(now, ["Jordan", "Riley"], setup_done=True, demo=False)
    assert done.title == "Good morning, Jordan and Riley."
    first = greeting(now, [], setup_done=False, demo=False)
    assert first.title == "Welcome to Pyggy."
    demo = greeting(now, ["Jordan", "Riley"], setup_done=True, demo=True)
    assert "sample household" in demo.line
    assert greeting(now, [], setup_done=True, demo=False).title == "Good morning."
    ny = greeting(datetime(2027, 1, 1, 10, tzinfo=UTC), ["Sam"], setup_done=True, demo=False)
    assert ny.title == "Happy new year, Sam."

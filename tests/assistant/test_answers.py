"""Pyggy fills every figure: sentences with numbers it didn't supply are left out."""

from datetime import date
from decimal import Decimal

from pyggy.assistant.answers import figures_from, shape

LOOKUPS = [
    {
        "result": {
            "tab": "Finances",
            "net_worth": Decimal("355646.12"),
            "this_month": {"spent": Decimal("4210.55")},
        }
    },
    {
        "result": {
            "tab": "Retirement",
            "today_plan": {"when_to_quit_est": "2041-03-01", "growth_pct": 7.0},
        }
    },
    {
        "result": {
            "tab": "Retirement",
            "rows": [{"row": "Investments", "now": Decimal(200000), "after": Decimal(184000)}],
        }
    },
]


def test_supplied_numbers_pass_rounded_as_written():
    s = shape(
        "Your net worth is $355,646. That's about $356k, or $355,600 rounded. "
        "You've spent $4,210.55 this month.",
        LOOKUPS,
    )
    assert len(s.sentences) == 3 and not s.dropped
    assert s.sentences[0].tabs == ("Finances",)


def test_invented_numbers_drop_the_sentence():
    s = shape("Net worth is $355,646. It will be $500,000 by 2030. Growth is 7%.", LOOKUPS)
    assert [x.text for x in s.sentences] == ["Net worth is $355,646.", "Growth is 7%."]
    assert s.dropped == ("It will be $500,000 by 2030.",)


def test_dates_changes_and_the_question_count():
    s = shape(
        "You could quit in March 2041. Selling first costs $16,000 of investments. "
        "A 20% fall is what you asked about.",
        LOOKUPS,
        question="What if the market falls 20%?",
    )
    assert len(s.sentences) == 3


def test_the_view_is_kept_apart_and_unchecked():
    s = shape("Net worth is $355,646.\n\nMy view: keep any one stock under 5%.", LOOKUPS)
    assert s.text == "Net worth is $355,646." and s.view == "keep any one stock under 5%."


def test_today_year_allowed_but_other_years_not():
    assert (
        len(shape("In 2026 you spent $4,210.55.", LOOKUPS, today=date(2026, 12, 22)).sentences) == 1
    )
    assert not shape("In 2019 you spent $4,210.55.", LOOKUPS).sentences


def test_figures_walk_dates_and_changes():
    values = {f.value for f in figures_from(LOOKUPS)}
    assert {Decimal(2041), Decimal(-16000), Decimal(16000)} <= values

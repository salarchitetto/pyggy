from datetime import date
from decimal import Decimal

from pyggy.ui.first_run import Defaults, apply_answers, build_questions


def test_eight_questions_with_defaults() -> None:
    qs = build_questions(Defaults(Decimal(8940), Decimal(6200), 38, Decimal(2350)), {})
    assert len(qs) == 8
    assert qs[3].title == "Do you own any property?"
    assert qs[1].default == "38"
    assert qs[2].default == "8,940"
    assert qs[2].live is not None
    assert qs[2].live(Decimal(8940)) == "A purchase of $447 or more would count as large for you."
    assert qs[5].choices[1] == ("3 months", "$18,600")
    assert qs[7].live is not None
    assert qs[7].live(Decimal(74400)) == "Your “enough” would be $1,860,000, est."


def test_apply_answers_profile_and_goals() -> None:
    answers = {
        0: "Me and a partner",
        1: "38",
        2: "8,940",
        3: ["The home I live in", "I’m thinking of buying"],
        4: "2,350",
        5: "3 months",
        6: ["A home", "Retirement", "A trip"],
        7: "74,400",
    }
    p, goals = apply_answers({"name": "x"}, [], answers, date(2026, 12, 22), Decimal(6200))
    assert p["birth_year"] == 1988
    assert p["partner"] == {"name": ""}
    assert p["take_home_month"] == "8940"
    assert p["housing_month"] == "2350"
    assert p["retirement_spending_goal"] == "74400"
    assert p["interview_done"] == "2026-12-22"
    assert p["homes"] == {"property": True, "buy": True}
    ids = [g["id"] for g in goals]
    assert ids == ["emergency", "down-payment", "trip"]
    assert goals[0]["target"] == "18600"


def test_skipped_answers_leave_profile_alone() -> None:
    p, goals = apply_answers(
        {"birth_year": 1990}, [{"id": "trip"}], {}, date(2026, 1, 1), Decimal(0)
    )
    assert p["birth_year"] == 1990
    assert goals == [{"id": "trip"}]


def test_homes_from_property_answer() -> None:
    from pyggy.ui.first_run import homes_from

    assert homes_from(["No, I rent"]) == {"property": False, "buy": False}
    assert homes_from(["A rental or second home"]) == {"property": True, "buy": False}
    assert homes_from(["No, I rent", "I’m thinking of buying"]) == {"property": False, "buy": True}

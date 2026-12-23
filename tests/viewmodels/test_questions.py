from pyggy.viewmodels.questions import (
    BY_ID,
    OWN_HOME,
    RENT,
    main_questions,
    page_questions,
    pages_for,
    toggle_multi,
)


def test_short_is_nine_full_is_twenty_one() -> None:
    short = [q.id for q in main_questions(False)]
    assert short == [
        "who",
        "kids",
        "age",
        "pay",
        "own",
        "housing",
        "emergency",
        "saving",
        "retired_spending",
    ]
    assert len(main_questions(True)) == 21
    assert len(pages_for(False)) == 5 and len(pages_for(True)) == 6  # Short has no "Yours"
    two = {"who": "Me and a partner"}
    both = {**two, "kids": "Yes"}
    assert len(main_questions(False, two)) == 11 and len(main_questions(True, two)) == 23
    assert len(main_questions(False, both)) == 14 and len(main_questions(True, both)) == 26


def test_blank_defaults_except_talk() -> None:
    assert all(q.default is None for q in main_questions(True) if q.id != "talk")
    assert BY_ID["talk"].default == "Politely"
    assert "Us and children" not in BY_ID["who"].options


def test_children_followups_only_when_they_apply() -> None:
    assert page_questions("kids", {"kids": "No"}, False) == []
    assert "kids" not in [p[0] for p in pages_for(False, {"kids": "No"})]
    kids = [q.id for q in page_questions("kids", {"kids": "Yes"}, False)]
    assert kids == ["kid_ages", "childcare", "college"]
    with_529 = [
        q.id
        for q in page_questions("kids", {"kids": "Yes", "college": "Half", "has_529": "Yes"}, False)
    ]
    assert {"college_yearly", "has_529", "balance_529", "invested_529"} <= set(with_529)
    no_help = [q.id for q in page_questions("kids", {"kids": "Yes", "college": "No"}, False)]
    assert "has_529" not in no_help


def test_rent_and_own_home_exclusive() -> None:
    q = BY_ID["own"]
    assert toggle_multi(q, [RENT], OWN_HOME) == [OWN_HOME]
    assert toggle_multi(q, [OWN_HOME, "I’m thinking of buying"], RENT) == [
        "I’m thinking of buying",
        RENT,
    ]
    d = BY_ID["debts"]
    assert toggle_multi(d, ["Student loans"], "Nothing else") == ["Nothing else"]


def test_apply_answers_children_and_homes() -> None:
    from datetime import date

    from pyggy.viewmodels.questions import apply_answers, kid_age_now

    today = date(2026, 12, 22)
    a = {
        "who": "Me and a partner",
        "names": ["Sam", "Alex"],
        "kids": "Yes",
        "kid_ages": [7, 3],
        "childcare": "1,450",
        "college": "Half",
        "has_529": "Yes",
        "balance_529": {"balance": "6,200", "monthly": "100"},
        "invested_529": "Yes",
        "age": [38, 36],
        "own": ["No, I rent", "I’m thinking of buying"],
        "towns": [{"name": "Springfield", "state": "NJ"}],
        "talk": "Politely",
    }
    res = apply_answers(a, today, {}, [])
    p = res.profile
    assert p["birth_year"] == 1988 and p["partner"]["name"] == "Alex"
    assert [k["age"] for k in p["kids"]] == [7, 3]
    assert p["childcare"] == {"monthly": "1450", "ends": "2028-09-01"}  # youngest turns 5
    colleges = [g for g in res.goals if g.get("kind") == "college"]
    assert [g["date"][:4] for g in colleges] == ["2037", "2041"] and colleges[0]["target"] == ""
    assert p["plan_529"]["balance"] == "6200" and p["homes"] == {"property": False, "buy": True}
    assert res.towns == [{"name": "Springfield", "state": "NJ"}]
    assert res.prefs["quit_polite"] is True
    assert kid_age_now(p["kids"][1], date(2029, 1, 1)) == 5  # ages go up over time
    assert "names" not in p["answers"]  # never store children's names; names live on profile


def test_skipped_answers_change_nothing() -> None:
    from datetime import date

    from pyggy.viewmodels.questions import apply_answers

    res = apply_answers({}, date(2026, 1, 1), {"birth_year": 1990}, [{"id": "trip"}])
    assert res.profile["birth_year"] == 1990 and res.goals == [{"id": "trip"}]


def test_two_linked_people_counts_and_options() -> None:
    from pyggy.viewmodels.questions import options_for

    two = {"who": "Me and a partner", "two_linked": True}
    assert len(main_questions(False, two)) == 11 and len(main_questions(True, two)) == 24
    kids = {**two, "kids": "Yes"}
    assert len(main_questions(False, kids)) == 14 and len(main_questions(True, kids)) == 27
    assert "Just me" not in options_for(BY_ID["who"], two)
    other = {"who": "Something else"}
    assert "Married, filing jointly" not in options_for(BY_ID["filing"], other)

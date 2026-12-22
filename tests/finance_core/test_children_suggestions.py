from finance_core.suggestions import CHILDREN_TAG, for_children, state_529_line

RULES = {
    "states": {
        "CA": {"break": "none", "verified": False},
        "TX": {"break": "none", "verified": True, "checked": "2026-12-22"},
    }
}


def test_none_without_children() -> None:
    assert (
        for_children(
            has_kids=False,
            college_share="half",
            plan={"has": "No"},
            emergency_months=1,
            state="CA",
            rules=RULES,
        )
        == []
    )


def test_529_suggestions_no_dollars_no_plan_names() -> None:
    look = for_children(
        has_kids=True,
        college_share="half",
        plan={"has": "No"},
        emergency_months=6,
        state="CA",
        rules=RULES,
    )
    assert [s.id for s in look] == ["kids-529-look"]
    s = look[0]
    assert s.tag == CHILDREN_TAG and s.value_year == 0 and "$" not in s.detail + s.math
    cash = for_children(
        has_kids=True,
        college_share="half",
        plan={"has": "Yes", "invested": "No, it’s in cash"},
        emergency_months=3,
        state="NJ",
        rules=RULES,
    )
    assert [s.id for s in cash] == ["kids-529-invest", "kids-cushion"]
    unsure = for_children(
        has_kids=True,
        college_share="all",
        plan={"has": "Not sure"},
        emergency_months=None,
        state="",
        rules=RULES,
    )
    assert [s.id for s in unsure] == ["kids-529-find"]


def test_state_line_says_may_unless_verified() -> None:
    assert "may" in state_529_line("CA", RULES)  # listed as none, but not checked yet
    assert "doesn’t give" in state_529_line("TX", RULES) and "2026-12-22" in state_529_line(
        "TX", RULES
    )
    assert "may" in state_529_line("", RULES)

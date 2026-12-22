from datetime import date
from decimal import Decimal as Dec

from finance_core.household import (
    college_draws,
    plan_529,
    spending_off_for_childcare,
    with_529,
)

GOALS = [
    {
        "id": "college-1",
        "kind": "college",
        "name": "College, child 1",
        "target": "40000",
        "date": "2037-09-01",
        "saved": "0",
        "monthly": "0",
    },
    {
        "id": "college-2",
        "kind": "college",
        "name": "College, child 2",
        "target": "",
        "date": "2041-09-01",
        "saved": "0",
        "monthly": "0",
    },
]


def test_529_counts_toward_college_and_linked_wins() -> None:
    typed = plan_529({"plan_529": {"has": "Yes", "balance": "6200", "monthly": "100"}}, None)
    assert typed is not None and typed.balance == Dec(6200) and not typed.linked
    linked = plan_529({"plan_529": {"has": "Yes", "balance": "6200", "monthly": "100"}}, Dec(9000))
    assert linked is not None and linked.balance == Dec(9000) and linked.linked  # not 15,200
    spread = with_529(GOALS, typed)
    assert spread[0]["saved"] == "3100" and spread[1]["monthly"] == "50"


def test_college_draws_need_an_amount() -> None:
    plan = plan_529({"plan_529": {"has": "Yes", "balance": "6200", "monthly": "100"}}, None)
    draws, missing = college_draws(GOALS, plan, date(2026, 12, 22))
    assert missing == ["College, child 2"]
    # $40,000 over the 4 years at 18 to 21: $10,000 a year; the 529 pays first
    pot = (Dec(6200) + Dec(100) * 129) / 2  # 9,550 for this child
    assert [d.month for d in draws] == [129, 141, 153, 165]
    assert draws[0].amount == Dec(10000) - pot
    assert [d.amount for d in draws[1:]] == [Dec(10000)] * 3


def test_childcare_drops_out_when_it_ends() -> None:
    profile = {"childcare": {"monthly": "1450", "ends": "2028-09-01"}}
    assert spending_off_for_childcare(profile, True, 2045) == Dec(1450) * 12
    assert spending_off_for_childcare(profile, False, 2045) == 0  # typed-in figure: unchanged
    assert spending_off_for_childcare(profile, True, 2027) == 0  # still paying then


def test_rentcast_slows_down_past_the_cap() -> None:
    from pyggy.services.housing import refresh_days

    assert refresh_days(3, 40) == 7  # weekly is fine
    assert refresh_days(10, 40) == 8  # 10 towns weekly would be ~43 a month
    assert refresh_days(40, 40) == 31


def test_freed_childcare_only_when_ticked() -> None:
    from finance_core.household import freed_childcare

    profile = {"childcare": {"monthly": "1450", "ends": "2028-09-01"}}
    assert freed_childcare(profile, date(2026, 12, 22), False) == []
    assert freed_childcare(profile, date(2026, 12, 22), True) == [(22, Dec(1450))]

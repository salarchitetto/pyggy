import json
from datetime import date
from decimal import Decimal
from importlib import resources

from finance_core.abroad import CountryRule, country_outcome

KW = dict(
    today=date(2026, 12, 1),
    monthly=Decimal(2000),
    growth=Decimal("0.07"),
    inflation=Decimal("0.025"),
    spending_year=Decimal(60000),
    extra_year=Decimal(6000),
    multiple=Decimal(25),
    age=38,
)


def test_cost_and_enough_from_cost_index() -> None:
    o = country_outcome(CountryRule("A", Decimal(50)), invested=Decimal(0), **KW)
    assert o.cost_year == Decimal(36000)  # 60,000 x 50% + 6,000
    assert o.enough == Decimal(900000)


def test_proof_of_income_can_set_enough() -> None:
    rule = CountryRule("B", Decimal(30), income_year=Decimal(48000))
    o = country_outcome(rule, invested=Decimal(0), **KW)
    assert o.enough == Decimal(1200000)  # 25 x 48,000 beats 25 x 24,000


def test_now_when_already_enough() -> None:
    o = country_outcome(CountryRule("C", Decimal(50)), invested=Decimal(2_000_000), **KW)
    assert o.now and o.go == date(2026, 12, 1)


def test_never_now_when_pension_needed_or_too_young_or_no_route() -> None:
    rich = Decimal(5_000_000)
    pension = country_outcome(
        CountryRule("P", Decimal(50), needs_pension=True), invested=rich, **KW
    )
    assert not pension.now and pension.go is None and pension.blocked == "Needs a pension"
    young = country_outcome(CountryRule("T", Decimal(30), min_age=50), invested=rich, **KW)
    assert not young.now and young.go == date(2038, 12, 1)
    none = country_outcome(CountryRule("V", Decimal(30), available=False), invested=rich, **KW)
    assert not none.now and none.blocked == "No retiree visa"


def test_built_in_list_is_fifteen_dated_countries() -> None:
    path = resources.files("pyggy.reference_data") / "retire_abroad" / "countries_2026.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["countries"]) == 15
    assert data["rules_checked"] == "2026-12"
    assert all(0 < c["cost_index"] < 100 for c in data["countries"])

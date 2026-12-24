"""Buy a home's monthly limit and each town's top price (made-up household)."""

from datetime import date
from decimal import Decimal

from pyggy.viewmodels.home import build_home


def _home(rent, profile=None, towns=None, settings=None):
    return build_home(
        today=date(2026, 12, 24),
        settings=settings or {},
        profile=profile or {},
        fred_rate=None,
        rent=Decimal(rent),
        cash=Decimal(80000),
        monthly_spending=Decimal(5000),
        invested=Decimal(0),
        monthly_invest=Decimal(0),
        retirement_spending=Decimal(0),
        taxable_gain_share=Decimal(0),
        tax_years={},
        towns_raw=towns or [],
        town_values={},
        listings_raw=[],
        nj_towns=[],
        counties=[],
    )


def test_limit_is_rent_times_one_point_four():
    assert _home(2500).monthly_limit() == Decimal(3500)


def test_a_limit_you_set_wins():
    assert _home(2500, settings={"monthly_limit": "4200"}).monthly_limit() == Decimal(4200)


def test_unknown_rent_falls_back_to_28_percent_of_gross_not_zero():
    profile = {"gross_income": 120000, "partner": {"gross_income": 60000}}
    assert _home(0, profile).monthly_limit() == Decimal(4200)  # 180k / 12 x 28%


def test_each_town_has_a_top_price_without_a_typical_price():
    towns = [{"name": "Exampletown", "state": "NJ", "tax_rate": "2.0"}]
    [town] = _home(2500, towns=towns).towns
    assert town.typical_price is None  # no Zillow price and none typed in
    assert town.limit_price and town.limit_price > 0


def test_rent_paid_by_check_falls_back_to_the_setup_answer(tmp_path):
    """No Rent purchases (rent paid by check): Buy a home uses the housing cost given in
    setup, so its limit isn't $0."""
    from datetime import UTC, datetime

    from pyggy.storage.db import connect
    from pyggy.storage.keys import new_key
    from pyggy.storage.repos import planning
    from pyggy.viewmodels.snapshot import build_app_snapshot
    from tests.fixtures.sparse_household import load

    with connect(tmp_path / "t.db", new_key()) as db:
        load(db, date(2026, 12, 24))
        profile = dict(planning.get_setting(db, "profile", {}) or {})
        profile["housing_month"] = 2400
        planning.set_setting(db, "profile", profile)
        snap = build_app_snapshot(db, datetime(2026, 12, 24, 18, tzinfo=UTC), "real")
    assert snap.home is not None
    assert snap.home.rent == Decimal(2400)
    assert snap.home.monthly_limit() == Decimal(3360)

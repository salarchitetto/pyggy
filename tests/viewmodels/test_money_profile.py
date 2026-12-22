"""Round 10 checks: one profile, the same figures on every tab."""

from datetime import UTC, datetime
from decimal import Decimal

from pyggy.context import open_demo_context
from pyggy.storage.repos import planning
from pyggy.viewmodels.snapshot import build_app_snapshot


def _snap(db):
    return build_app_snapshot(db, datetime.now(UTC), "demo")


def test_each_month_categories_add_up_to_its_total():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        money = _snap(db).money
        for m in money.months:
            assert sum(m.by_category.values(), Decimal(0)) == m.spending
        db.close()
    finally:
        ctx.close()


def test_invested_by_month_matches_retirement_years_and_saved_plus_market():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        s = _snap(db)
        money, r = s.money, s.retirement
        year = money.today.year
        assert r.invested_this_year == money.invested.year_total(year)
        for row in r.years:
            assert row.invested == money.invested.year_total(row.year)
        c = money.change()
        assert c is not None and c.saved + c.market + c.added == c.total
        db.close()
    finally:
        ctx.close()


def test_typed_normal_wins_on_every_tab():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        planning.set_setting(db, "profile_typed", {"Dining": "999"})
        s = _snap(db)
        assert s.money.normal("Dining") == Decimal("999")
        budgets = {c.category: c.budget for c in s.finances.categories}
        assert budgets.get("Dining") == Decimal("999")  # This month and Finances use it
        db.close()
    finally:
        ctx.close()

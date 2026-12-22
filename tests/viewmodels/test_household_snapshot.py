from datetime import UTC, datetime

from pyggy.context import open_demo_context
from pyggy.storage.repos import planning
from pyggy.viewmodels.snapshot import build_app_snapshot


def test_children_flow_into_retirement_and_goals() -> None:
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        before = build_app_snapshot(db, datetime.now(UTC), "demo")
        assert "Kids" not in before.category_names  # nothing about children without any
        profile = planning.get_setting(db, "profile", {})
        profile.update(
            {
                "has_kids": "Yes",
                "kids": [{"age": 7, "as_of": "2026-12-22"}],
                "plan_529": {"has": "Yes", "balance": "6000", "monthly": "100"},
            }
        )
        planning.set_setting(db, "profile", profile)
        goals = planning.get_setting(db, "goals", [])
        goals += [
            {
                "id": "college-1",
                "kind": "college",
                "name": "College, child 1",
                "target": "80000",
                "date": "2037-09-01",
                "saved": "0",
                "monthly": "0",
            },
            {
                "id": "college-2",
                "kind": "college",
                "name": "College, child 2",
                "target": "",
                "date": "2040-09-01",
                "saved": "0",
                "monthly": "0",
            },
        ]
        planning.set_setting(db, "goals", goals)
        after = build_app_snapshot(db, datetime.now(UTC), "demo")
        r0, r1 = before.retirement, after.retirement
        assert r0 is not None and r1 is not None
        assert len(r1.college_lumps) == 4 and all(x.amount < 0 for x in r1.college_lumps)
        assert "College, child 2 isn’t included yet" in r1.household_note
        o0 = r0.outlook(r0.growth_default, r0.monthly_default, r0.spending_default)
        o1 = r1.outlook(r1.growth_default, r1.monthly_default, r1.spending_default)
        assert (o1.reach_mid or 10**6) >= (o0.reach_mid or 10**6)  # college pushes it later
        assert "Kids" in after.category_names
        college = [g for g in after.planner.goals if g.name.startswith("College")]
        assert college and college[0].saved == 3000  # the 529, split over both goals
        db.close()
    finally:
        ctx.close()

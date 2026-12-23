from datetime import UTC, date, datetime

from pyggy.assistant.suggest import suggestions
from pyggy.context import open_demo_context
from pyggy.viewmodels.snapshot import build_app_snapshot


def test_four_to_six_from_their_own_numbers():
    ctx = open_demo_context(date(2026, 12, 21))
    db = ctx.open_db()
    snap = build_app_snapshot(db, datetime(2026, 12, 22, 12, tzinfo=UTC), "demo")
    db.close()
    ctx.close()
    got = suggestions(snap)
    assert 4 <= len(got) <= 6, got
    assert all(s.figure for s in got)
    assert not any("childcare" in s.question for s in got) or snap.profile.get("has_kids") == "Yes"
    assert not any("home" in s.question for s in got)  # Buy a home not passed as a tab

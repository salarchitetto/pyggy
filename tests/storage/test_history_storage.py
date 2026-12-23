"""Round 10 storage: the migration keeps every row and leaves a copy; history is dated."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from finance_core.models import BalanceSnapshot
from pyggy.services import history
from pyggy.storage import migrations
from pyggy.storage.db import connect
from pyggy.storage.repos import planning, snapshots


def _v3(path, key):
    """A database as an older version left it: schema v3 with some data."""
    real = migrations.MIGRATIONS
    migrations.MIGRATIONS = tuple(m for m in real if m.version <= 3)
    migrations.LATEST_VERSION = 3
    try:
        import pyggy.storage.db as dbmod

        dbmod.LATEST_VERSION = 3
        db = connect(path, key)
        db.execute(  # the v3 columns, as that version wrote them
            "INSERT INTO accounts (id, name, type, owner, created_at) "
            "VALUES ('chk', 'Checking', 'checking', 'self', '2026-03-01T00:00:00+00:00')"
        )
        snapshots.append_balances(
            db, [BalanceSnapshot("chk", datetime(2026, 3, 1, tzinfo=UTC), Decimal("42"))]
        )
        db.close()
    finally:
        migrations.MIGRATIONS = real
        migrations.LATEST_VERSION = real[-1].version
        dbmod.LATEST_VERSION = real[-1].version


def test_migration_keeps_rows_and_a_copy_for_30_days(tmp_path, key):
    import os
    import time

    path = tmp_path / "pyggy.db"
    _v3(path, key)
    db = connect(path, key)
    assert migrations.current_version(db.conn) == migrations.LATEST_VERSION
    assert db.execute("SELECT count(*) FROM balance_snapshots").fetchone()[0] == 1
    copies = list(tmp_path.glob("pyggy.db.before-v*"))
    assert len(copies) == 1 and b"Checking" not in copies[0].read_bytes()  # still encrypted
    db.close()
    connect(path, key).close()  # the next launch keeps it: things can show up later
    assert copies[0].exists()
    old = time.time() - 31 * 86400
    os.utime(copies[0], (old, old))
    connect(path, key).close()  # after 30 days it goes
    assert not list(tmp_path.glob("pyggy.db.before-v*"))


def test_failed_migration_restores_the_copy(tmp_path, key, monkeypatch):
    path = tmp_path / "pyggy.db"
    _v3(path, key)
    bad = migrations.Migration(99, "broken", "CREATE TABLE x (a); SELECT nope FROM nowhere;")
    monkeypatch.setattr(migrations, "MIGRATIONS", (*migrations.MIGRATIONS, bad))
    monkeypatch.setattr(migrations, "LATEST_VERSION", 99)
    import pyggy.storage.db as dbmod

    monkeypatch.setattr(dbmod, "LATEST_VERSION", 99)
    with pytest.raises(Exception):  # noqa: B017 - any failure must restore
        connect(path, key)
    monkeypatch.undo()
    db = connect(path, key, migrate=False)
    assert migrations.current_version(db.conn) == 3  # untouched
    assert db.execute("SELECT count(*) FROM balance_snapshots").fetchone()[0] == 1
    db.close()


def test_settings_and_answers_keep_their_history(db):
    planning.set_setting(db, "budgets", {"Dining": 300})
    planning.set_setting(db, "budgets", {"Dining": 300})  # no change, no row
    planning.set_setting(db, "budgets", {"Dining": 250})
    rows = db.execute("SELECT value FROM setting_history WHERE key='budgets'").fetchall()
    assert len(rows) == 2
    planning.set_setting(db, "profile", {"answers": {"kids": "Yes", "kid_ages": [4]}})
    planning.set_setting(db, "profile", {"answers": {"kids": "Yes", "kid_ages": [5]}})
    changes = [q for q, _v, _c in planning.answer_history(db)]
    assert changes == ["kids", "kid_ages", "kid_ages"]


def test_daily_records_add_once_a_day_and_skip_examples(db):
    planning.set_setting(
        db,
        "properties",
        [
            {"id": "h1", "own_value": "400000", "loan": {"balance": "250000"}},
            {"id": "ex", "own_value": "1", "example": True},
        ],
    )
    now = datetime(2026, 12, 22, 9, tzinfo=UTC)
    assert history.record_daily(db, now) == 2
    assert history.record_daily(db, now.replace(hour=18)) == 0  # same day: nothing new
    values = history.daily_records(db, history.PROPERTY_VALUE)
    assert list(values) == ["h1"]

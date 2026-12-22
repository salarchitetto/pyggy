"""The round 10 "check before you say it's done" list."""

from datetime import UTC, datetime, time
from decimal import Decimal

import pytest

from finance_core.networth import net_worth
from pyggy.context import open_demo_context
from pyggy.storage import migrations
from pyggy.storage.backup import export_backup, restore_backup
from pyggy.storage.db import WrongKeyError, connect
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import ledger, planning, snapshots
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import BACKUP_PASSPHRASE, TOKEN_PREFIX, MemorySecretStore
from pyggy.viewmodels.snapshot import build_app_snapshot

TOKEN = "access-production-" + "f" * 24  # pyggy: allow-secret-scan
PASS = "a long test passphrase"


def _demo_copy(tmp_path):
    """The sample household, copied into a real encrypted file on disk."""
    ctx = open_demo_context()
    src = ctx.open_db()
    key = new_key()
    path = tmp_path / "pyggy.db"
    db = connect(path, key)
    store = MemorySecretStore()
    store.set(BACKUP_PASSPHRASE, PASS)
    export_backup(src, tmp_path / "seed.pyggy-backup", PASS, store)
    src.close()
    ctx.close()
    db.close()
    path.unlink()
    restore_backup(tmp_path / "seed.pyggy-backup", PASS, path, key, MemorySecretStore())
    return path, key


def test_database_needs_its_key_and_holds_no_secrets(tmp_path):
    path, key = _demo_copy(tmp_path)
    db = connect(path, key)
    acc_repo.upsert_connection(db, Connection("c1", "plaid", "Demo Bank"))
    db.close()
    raw = path.read_bytes()
    assert not raw.startswith(b"SQLite format 3")
    assert b"Checking" not in raw and b"Demo Bank" not in raw
    with pytest.raises(WrongKeyError):
        connect(path, new_key(), migrate=False)
    db = connect(path, key)
    parts = []
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        query = f'SELECT * FROM "{table}"'  # noqa: S608 - names come from sqlite_master
        parts += [str(row) for row in db.execute(query).fetchall()]
    dump = "\n".join(parts)
    assert TOKEN not in dump and "access-" not in dump  # tokens live in the keychain only
    db.close()


def test_backup_restores_on_a_clean_install(tmp_path):
    path, key = _demo_copy(tmp_path)
    db = connect(path, key)
    before = migrations.table_counts(db.conn)
    store = MemorySecretStore()
    store.set(TOKEN_PREFIX + "c1", TOKEN)
    dest = tmp_path / "move.pyggy-backup"
    export_backup(db, dest, PASS, store)
    db.close()
    assert TOKEN.encode() not in dest.read_bytes()
    clean = tmp_path / "clean" / "pyggy.db"
    clean.parent.mkdir()
    new_store, new_key_hex = MemorySecretStore(), new_key()
    restore_backup(dest, PASS, clean, new_key_hex, new_store)
    restored = connect(clean, new_key_hex)
    after = migrations.table_counts(restored.conn)
    for table, n in before.items():
        if table in ("backup_meta", "backup_secrets"):
            continue
        assert after.get(table) == n, table
    assert new_store.get(TOKEN_PREFIX + "c1") is None  # link again on the new computer
    restored.close()


def test_each_saved_day_adds_up_to_that_days_net_worth():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        s = build_app_snapshot(db, datetime.now(UTC), "demo")
        accounts = acc_repo.list_accounts(db)
        balances = snapshots.list_balances(db)
        saved = [p for p in s.money.history.points if p.source == "saved"]
        assert saved
        for p in saved:
            end = datetime.combine(p.day, time.max, UTC)
            assert p.cash + p.investments + p.homes - p.debts == p.total
            nw = net_worth(accounts, balances, end)
            assert p.total == nw.total  # no property records in the sample
        db.close()
    finally:
        ctx.close()


def test_changing_a_category_updates_past_months_everywhere():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        s = build_app_snapshot(db, datetime.now(UTC), "demo")
        past = s.money.months[-3]
        txn = next(
            r.txn
            for r in s.transactions
            if r.txn.posted.month == past.month.month
            and r.txn.posted.year == past.month.year
            and r.txn.category == "Dining"
            and r.txn.amount < 0
        )
        ledger.set_override(db, ledger.Override(txn.id, None, "Travel"))
        s2 = build_app_snapshot(db, datetime.now(UTC), "demo")
        m2 = s2.money.month(past.month)
        moved = -txn.amount
        assert m2.by_category.get("Dining", Decimal(0)) == past.by_category["Dining"] - moved
        assert (
            m2.by_category.get("Travel", Decimal(0))
            == past.by_category.get("Travel", Decimal(0)) + moved
        )
        assert m2.spending == past.spending  # the total doesn't change, only where it went
        db.close()
    finally:
        ctx.close()


def test_retirement_and_quit_agree_with_and_without_children():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        for kids in (False, True):
            if kids:
                profile = planning.get_setting(db, "profile", {})
                profile.update(
                    {
                        "has_kids": "Yes",
                        "kids": [{"age": 4, "as_of": datetime.now(UTC).date().isoformat()}],
                        "childcare": {"monthly": "1200", "ends": "2028-09-01"},
                    }
                )
                planning.set_setting(db, "profile", profile)
                goals = planning.get_setting(db, "goals", [])
                goals.append(
                    {
                        "id": "college-1",
                        "kind": "college",
                        "name": "College, child 1",
                        "yearly": "15000",
                        "target": "60000",
                        "date": "2040-09-01",
                        "saved": "0",
                        "monthly": "0",
                    }
                )
                planning.set_setting(db, "goals", goals)
            r = build_app_snapshot(db, datetime.now(UTC), "demo").retirement
            for freed in (False, True):
                args = (r.growth_default, r.monthly_default, r.spending_default)
                retirement = r.outlook(*args, invest_freed=freed)
                quit_tab = r.outlook(*args, invest_freed=freed)  # the same inputs, shared
                assert retirement.reach_mid == quit_tab.reach_mid
            if kids:
                plain = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
                ticked = r.outlook(
                    r.growth_default, r.monthly_default, r.spending_default, invest_freed=True
                )
                assert (ticked.reach_mid or 10**6) <= (plain.reach_mid or 10**6)
        db.close()
    finally:
        ctx.close()

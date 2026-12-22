from datetime import UTC, datetime

import pytest

from pyggy.services.data_admin import (
    NoPassphraseError,
    backup_now,
    delete_everything,
    weekly_due,
)
from pyggy.storage.backup import read_backup_info
from pyggy.storage.repos import planning
from pyggy.storage.secrets import BACKUP_PASSPHRASE, DB_KEY, MemorySecretStore

PASS = "a long test passphrase"


def test_back_up_now_needs_a_passphrase_then_runs(tmp_path, db):
    store = MemorySecretStore()
    with pytest.raises(NoPassphraseError):
        backup_now(db, store, tmp_path / "b")
    store.set(BACKUP_PASSPHRASE, PASS)
    dest, _when = backup_now(db, store, tmp_path / "b", datetime(2026, 12, 22, tzinfo=UTC))
    assert dest.exists() and read_backup_info(dest, PASS)
    assert PASS.encode() not in dest.read_bytes()


def test_weekly_backup_only_when_on_and_due(db):
    store = MemorySecretStore()
    store.set(BACKUP_PASSPHRASE, PASS)
    assert not weekly_due(db, store)
    planning.set_setting(db, "weekly_backup", True)
    assert weekly_due(db, store)
    planning.set_setting(db, "last_backup_at", datetime.now(UTC).isoformat())
    assert not weekly_due(db, store)


def test_delete_everything_removes_database_and_keys(tmp_path):
    db_path, salt = tmp_path / "pyggy.db", tmp_path / "pyggy.salt"
    for p in (db_path, salt, tmp_path / "pyggy.db-wal", tmp_path / "pyggy.db.before-v4"):
        p.write_bytes(b"x")
    keep = tmp_path / "elsewhere.pyggy-backup"
    keep.write_bytes(b"x")
    store = MemorySecretStore()
    store.set(DB_KEY, "k")
    store.set("token:abc", "t")
    delete_everything(db_path, salt, store)
    assert not db_path.exists() and not salt.exists() and store.names() == []
    assert keep.exists()  # backups saved elsewhere aren't deleted

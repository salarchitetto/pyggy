from datetime import UTC, datetime
from decimal import Decimal

import pytest

from finance_core.models import Account, AccountType, BalanceSnapshot
from pyggy.storage.backup import (
    WrongPassphraseError,
    export_backup,
    read_backup_info,
    restore_backup,
)
from pyggy.storage.db import connect
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import snapshots
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import PLAID_SECRET_SANDBOX, TOKEN_PREFIX, MemorySecretStore

PASS = "a long test passphrase"


def _populate(db):
    acc_repo.upsert_account(db, Account("chk", "Checking", AccountType.CHECKING))
    snapshots.append_balances(
        db, [BalanceSnapshot("chk", datetime(2026, 3, 1, tzinfo=UTC), Decimal("42.00"))]
    )


def test_backup_roundtrip_to_new_computer(tmp_path, db):
    _populate(db)
    acc_repo.upsert_connection(db, Connection("conn1", "plaid", "Demo Bank"))
    old_store = MemorySecretStore()
    old_store.set(TOKEN_PREFIX + "conn1", "access-sandbox-fake")  # pyggy: allow-secret-scan
    old_store.set(PLAID_SECRET_SANDBOX, "fake-secret")
    dest = tmp_path / "move.pyggy-backup"
    info = export_backup(db, dest, PASS, old_store)
    assert info.secret_count == 0  # nothing secret ever leaves the keychain
    assert b"Checking" not in dest.read_bytes()  # encrypted

    assert read_backup_info(dest, PASS).secret_count == 0
    with pytest.raises(WrongPassphraseError):
        read_backup_info(dest, "not the passphrase")

    new_store, target, key = MemorySecretStore(), tmp_path / "new" / "pyggy.db", new_key()
    target.parent.mkdir()
    restore_backup(dest, PASS, target, key, new_store)
    assert new_store.get(TOKEN_PREFIX + "conn1") is None
    assert new_store.get(PLAID_SECRET_SANDBOX) is None
    restored = connect(target, key)
    conn = acc_repo.get_connection(restored, "conn1")
    assert conn is not None and conn.status == "disconnected"  # link again on this computer
    assert [a.id for a in acc_repo.list_accounts(restored)] == ["chk"]
    assert snapshots.list_balances(restored)[0].current == Decimal("42.00")
    tables = {r[0] for r in restored.execute("SELECT name FROM sqlite_master").fetchall()}
    assert "backup_meta" not in tables and "backup_secrets" not in tables
    restored.close()


def test_restore_keeps_previous_database(tmp_path, db):
    _populate(db)
    dest = tmp_path / "b.pyggy-backup"
    export_backup(db, dest, PASS, MemorySecretStore())
    target, key = tmp_path / "pyggy.db", new_key()
    connect(target, key).close()
    restore_backup(dest, PASS, target, key, MemorySecretStore())
    assert list(tmp_path.glob("pyggy.db.before-restore-*"))


def test_short_passphrase_and_existing_file(tmp_path, db):
    with pytest.raises(ValueError):
        export_backup(db, tmp_path / "x", "short", MemorySecretStore())
    (tmp_path / "exists").write_text("")
    with pytest.raises(FileExistsError):
        export_backup(db, tmp_path / "exists", PASS, MemorySecretStore())


def test_wrong_passphrase_on_restore(tmp_path, db):
    dest = tmp_path / "b.pyggy-backup"
    export_backup(db, dest, PASS, MemorySecretStore())
    with pytest.raises(WrongPassphraseError):
        restore_backup(dest, "nope nope nope", tmp_path / "t.db", new_key(), MemorySecretStore())
    assert not (tmp_path / "t.db").exists()


def test_api_keys_never_go_into_a_backup(tmp_path, db):
    import sqlcipher3

    from pyggy.storage.secrets import API_KEY_NAMES

    store = MemorySecretStore()
    for name in API_KEY_NAMES:
        store.set(name, f"value-of-{name}")
    dest = tmp_path / "k.pyggy-backup"
    export_backup(db, dest, PASS, store)
    conn = sqlcipher3.connect(str(dest))
    conn.execute(f"PRAGMA key = '{PASS}'")
    names = {r[0] for r in conn.execute("SELECT name FROM backup_secrets")}
    conn.close()
    assert not names & API_KEY_NAMES

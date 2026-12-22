import pytest

from pyggy.context import REAL, AppContext
from pyggy.services import lock
from pyggy.storage.db import WrongKeyError, connect
from pyggy.storage.keys import derive_passphrase_key, new_key
from pyggy.storage.repos import planning
from pyggy.storage.secrets import DB_KEY, MemorySecretStore


def test_lock_and_unlock_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("PYGGY_DATA_DIR", str(tmp_path))
    from pyggy import paths

    store = MemorySecretStore()
    key = new_key()
    store.set(DB_KEY, key)
    ctx = AppContext(REAL, paths.database_path(), key, store, "keychain")
    db = ctx.open_db()
    planning.set_setting(db, "profile", {"name": "Sam"})
    db.close()

    lock.set_password(ctx, "correct horse")
    assert lock.is_locked() and store.get(DB_KEY) is None
    with pytest.raises(WrongKeyError):
        connect(paths.database_path(), key)  # the old key no longer opens it
    derived = derive_passphrase_key("correct horse", paths.salt_path())
    db = connect(paths.database_path(), derived)
    assert planning.get_setting(db, "profile", {})["name"] == "Sam"
    db.close()

    lock.remove_password(ctx)
    assert not lock.is_locked() and store.get(DB_KEY) == ctx.key
    db = connect(paths.database_path(), ctx.key)
    assert planning.get_setting(db, "profile", {})["name"] == "Sam"
    db.close()


def test_short_password_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("PYGGY_DATA_DIR", str(tmp_path))
    ctx = AppContext(REAL, tmp_path / "x.db", new_key(), MemorySecretStore(), "keychain")
    with pytest.raises(ValueError):
        lock.set_password(ctx, "short")

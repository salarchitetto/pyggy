"""Which data the app is showing, and how to open it.

Each thread opens its own connection with ``open_db()``: SQLCipher connections can't be
shared across threads, and with a raw key, opening one is cheap.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pyggy import paths
from pyggy.storage.db import Database, connect
from pyggy.storage.keys import derive_passphrase_key, get_or_create_keychain_key, new_key
from pyggy.storage.secrets import (
    KeyringSecretStore,
    MemorySecretStore,
    SecretStore,
    SecretStoreError,
)

DEMO = "demo"
REAL = "real"


@dataclass
class AppContext:
    mode: str
    db_path: Path
    key: str
    secrets: SecretStore
    key_source: str  # "keychain", "passphrase" or "demo"
    _temp_dir: Path | None = field(default=None, repr=False)

    @property
    def is_demo(self) -> bool:
        return self.mode == DEMO

    def open_db(self) -> Database:
        return connect(self.db_path, self.key)

    def close(self) -> None:
        if self._temp_dir is not None:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None


def open_demo_context(end: date | None = None) -> AppContext:
    """A throwaway, encrypted demo database in a temp folder, deleted on close."""
    from pyggy.services.demo import load_demo

    temp = Path(tempfile.mkdtemp(prefix="pyggy-demo-"))
    ctx = AppContext(DEMO, temp / "demo.db", new_key(), MemorySecretStore(), "demo", temp)
    with ctx.open_db() as db:
        load_demo(db, end)
    return ctx


def open_real_context(ask_passphrase: Callable[[bool], str | None]) -> AppContext | None:
    """Open the user's own database.

    ``ask_passphrase(creating)`` is called when no keychain is available, or when the database
    was set up with a passphrase (a salt file exists). It returns None if the user cancels.
    """
    db_path = paths.database_path()
    salt = paths.salt_path()
    store: SecretStore
    if salt.exists():
        key_source = "passphrase"
    else:
        key_source = "keychain"
        try:
            store = KeyringSecretStore()
            if not KeyringSecretStore.available():
                raise SecretStoreError("no keychain backend")
            key, _created = get_or_create_keychain_key(store)
        except SecretStoreError:
            key_source = "passphrase"

    if key_source == "passphrase":
        passphrase = ask_passphrase(not db_path.exists())
        if not passphrase:
            return None
        key = derive_passphrase_key(passphrase, salt)
        store = KeyringSecretStore() if KeyringSecretStore.available() else MemorySecretStore()
    ctx = AppContext(REAL, db_path, key, store, key_source)
    ctx.open_db().close()  # raises WrongKeyError for a wrong passphrase
    return ctx

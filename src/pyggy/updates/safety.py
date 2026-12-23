"""Before an update: back up the database and check the backup opens; note which keys and
sign-ins can be read. After: check the new version can still read them.

The OS password store is only ever *read* here, never written or deleted, and only the
names of entries are noted (they're already listed in the keychain's own index). Values are
never copied, logged or saved.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from pyggy.storage.backup import restore_snapshot, snapshot_database, verify_snapshot
from pyggy.storage.db import Database
from pyggy.storage.migrations import table_counts
from pyggy.storage.secrets import DB_KEY, SecretStore, SecretStoreError

log = logging.getLogger(__name__)


def back_up(db: Database, key_hex: str, destination: Path) -> None:
    """Back up, then open the backup and compare it with the database. Raises on any
    problem, and then the half-made backup is deleted."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        expected = table_counts(db.conn)
        snapshot_database(db, destination, key_hex)
        verify_snapshot(destination, key_hex, expected)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def put_back(snapshot: Path, db_path: Path) -> None:
    restore_snapshot(snapshot, db_path)


def readable_secrets(store: SecretStore, key_source: str) -> list[str]:
    """Names of the entries this version can read now (never their values)."""
    try:
        names = set(store.names())
        if key_source == "keychain":
            names.add(DB_KEY)
        return sorted(n for n in names if store.get(n) is not None)
    except SecretStoreError:
        log.warning("couldn't read the password store before updating")
        return []


def unreadable_secrets(store: SecretStore, names: list[str]) -> list[str]:
    """Which of ``names`` this version can't read."""
    missing = []
    for name in names:
        try:
            if store.get(name) is None:
                missing.append(name)
        except SecretStoreError:
            missing.append(name)
    return missing


def tree_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            p = Path(root) / name
            if not p.is_symlink():
                total += p.stat().st_size
    return total
